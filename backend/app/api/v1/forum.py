"""论坛接口：学习小组与帖子。

## 为什么要有这个模块

论坛列表页早前只读前端的静态数据 —— 后端明明有 `forum_groups` /
`forum_posts` 两张表、种子脚本也确实导入了内容，却**没有任何读接口**，
于是论坛页既读不到后端写入的内容，也没法把新建的帖子落库。

本模块提供最小可用的读接口：

- `GET /api/forum/groups` —— 小组列表（按可见范围过滤）
- `GET /api/forum/posts` —— 帖子列表（只返回已发布的）

可见范围与资源一致（设计书 §2.5「可见范围与使用许可分离」）：
`public` 全校可见，`campus` 校内可见，`members` 仅成员可见。
未登录访客只能看到 `public`。
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import func, or_, select
from app.models.teacher_ops import ForumJoinRequest, TeacherNotice
from app.models.users import UserRole, Role

from app.api.deps import CurrentUser, DbSession
from app.models.resources import ForumGroup, ForumGroupMember, ForumPost
from app.services import group_service

router = APIRouter(prefix="/api/forum", tags=["forum"])

# 访客可见的可见范围
_PUBLIC_VISIBILITIES = ("public",)


def _load_json_array(raw: str | None) -> list[Any]:
    """把 channels / rules 里的 JSON 文本读成数组。

    库里存的是 TEXT，内容是 JSON 数组 —— 读出来是字符串，
    前端要的是数组。解析失败就返回空数组，不要把异常抛给调用方
    （一条脏数据不该让整个列表页打不开）。
    """
    if not raw:
        return []
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        return []
    return value if isinstance(value, list) else []


def visible_groups(ctx):
    allowed = ForumGroup.visibility == "public"
    if ctx.user_id:
        joined = select(ForumGroupMember.group_id).where(ForumGroupMember.user_id == ctx.user_id)
        allowed = or_(allowed, ForumGroup.visibility == "campus", ForumGroup.id.in_(joined),
                      ForumGroup.creator_id == ctx.user_id,
                      ForumGroup.id.in_(ctx.capability_scope("group_owner").get("group_ids", [])))
    return (ForumGroup.status == "active") & allowed


@router.get("/groups")
def list_groups(ctx: CurrentUser, db: DbSession) -> dict[str, Any]:
    """学习小组列表。"""
    rows = db.scalars(select(ForumGroup).where(visible_groups(ctx)).order_by(
        ForumGroup.member_count.desc(), ForumGroup.created_at.desc()
    ).limit(100)).all()
    ids = [g.id for g in rows]
    member_roles = {
        m.group_id: m.role
        for m in db.execute(select(ForumGroupMember).where(
            ForumGroupMember.user_id == ctx.user_id, ForumGroupMember.group_id.in_(ids)
        )).scalars().all()
    } if ctx.user_id else {}
    joined = set(member_roles.keys())
    joined.update(g.id for g in rows if g.creator_id and g.creator_id == ctx.user_id)
    pending = set(db.scalars(select(ForumJoinRequest.group_id).where(
        ForumJoinRequest.applicant_id == ctx.user_id, ForumJoinRequest.group_id.in_(ids),
        ForumJoinRequest.status == "pending"
    ))) if ctx.user_id else set()
    teachers = set(db.scalars(select(UserRole.user_id).join(Role, Role.id == UserRole.role_id).where(
        UserRole.user_id.in_([g.creator_id for g in rows]), Role.code == "teacher"
    )))
    notices = {}
    if joined:
        for notice in db.scalars(select(TeacherNotice).where(
            TeacherNotice.group_id.in_(joined), TeacherNotice.state == "published",
            TeacherNotice.pinned.is_(True), TeacherNotice.published_at <= datetime.now(),
            or_(TeacherNotice.expires_at.is_(None), TeacherNotice.expires_at > datetime.now()),
        ).order_by(TeacherNotice.published_at.desc(), TeacherNotice.id.desc())):
            notices.setdefault(notice.group_id, []).append({
                "id": notice.id, "title": notice.title, "body": notice.body or "",
            })

    items = [
        {
            "group_id": g.id,
            "name": g.name,
            "description": g.description or "",
            "creator_id": g.creator_id,
            "can_leave": g.id in joined and g.creator_id != ctx.user_id,
            "teacher_created": g.creator_id in teachers,
            "membership": "joined" if g.id in joined else "pending" if g.id in pending else "none",
            "my_role": member_roles.get(g.id) or ("owner" if g.creator_id and g.creator_id == ctx.user_id else ""),
            "can_manage": group_service.can_manage_group(ctx, g),
            "applications_paused": bool(g.applications_paused),
            "status": g.status,
            "goal": g.goal or "",
            "notices": notices.get(g.id, []),
            "join_policy": g.join_policy,
            "visibility": g.visibility,
            "channels": _load_json_array(g.channels),
            "rules": _load_json_array(g.rules),
            "member_count": g.member_count,
            "created_at": g.created_at.isoformat() if g.created_at else None,
        }
        for g in rows
    ]
    return {"total": len(items), "items": items}


@router.get("/posts")
def list_posts(
    ctx: CurrentUser,
    db: DbSession,
    group_id: str | None = None,
    include_replies: bool = False,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> dict[str, Any]:
    """帖子列表。只返回已发布的顶层帖子；回复通过帖子详情回读。"""
    groups = select(ForumGroup.id).where(visible_groups(ctx))
    allowed = ForumPost.group_id.in_(groups)
    if ctx.user_id:
        allowed = or_(allowed, ForumPost.group_id.is_(None))
    query = select(ForumPost).where(ForumPost.status == "published", allowed)
    if not include_replies:
        query = query.where(ForumPost.parent_post_id.is_(None))
    if group_id:
        query = query.where(ForumPost.group_id == group_id)
    total = db.scalar(select(func.count()).select_from(query.subquery()))

    rows = db.execute(
        query.order_by(ForumPost.created_at.desc()).limit(limit).offset(offset)
    ).scalars().all()

    author_names, group_names = _display_maps(db, rows)
    items = [
        _post_payload(p, author_names, group_names)
        for p in rows
    ]
    return {"total": total, "items": items, "limit": limit, "offset": offset}


def _display_maps(db, posts) -> tuple[dict[str, str], dict[str, str]]:
    """批量取作者显示名与小组名（缺失给明确文案，不逐条查库）。"""
    author_ids = {p.author_id for p in posts if p.author_id}
    group_ids = {p.group_id for p in posts if p.group_id}
    author_names: dict[str, str] = {}
    group_names: dict[str, str] = {}
    if author_ids:
        from app.models.users import User

        for uid, name in db.execute(
            select(User.id, User.display_name).where(User.id.in_(author_ids))
        ).all():
            author_names[uid] = name or "作者未公开"
    if group_ids:
        for gid, name in db.execute(
            select(ForumGroup.id, ForumGroup.name).where(ForumGroup.id.in_(group_ids))
        ).all():
            group_names[gid] = name
    return author_names, group_names


def _post_payload(p: ForumPost, author_names: dict[str, str], group_names: dict[str, str]) -> dict[str, Any]:
    return {
        "post_id": p.id,
        "group_id": p.group_id,
        "group_name": group_names.get(p.group_id or "", "小组已不可用") if p.group_id else "",
        "parent_post_id": p.parent_post_id,
        "author_id": p.author_id,
        "author_name": author_names.get(p.author_id or "", "作者未公开"),
        "title": p.title,
        "body": p.body,
        "kind": p.kind,
        "status": p.status,
        "version": p.version or 1,
        "resolved": bool(p.resolved),
        "created_at": p.created_at.isoformat() if p.created_at else None,
    }


@router.get("/posts/{post_id}")
def get_post(post_id: str, ctx: CurrentUser, db: DbSession) -> dict[str, Any]:
    """帖子详情与回复列表。范围按当前权限重新判断，无权返回 404。"""
    post = db.get(ForumPost, post_id)
    if post is None or post.status not in ("published", "review"):
        raise HTTPException(status_code=404, detail="帖子不存在或当前不可见")
    if post.group_id:
        allowed_group = db.scalar(
            select(ForumGroup.id).where(visible_groups(ctx), ForumGroup.id == post.group_id)
        )
        if allowed_group is None:
            raise HTTPException(status_code=404, detail="帖子不存在或当前不可见")
    elif not ctx.user_id:
        raise HTTPException(status_code=404, detail="帖子不存在或当前不可见")

    replies = db.execute(
        select(ForumPost)
        .where(
            ForumPost.parent_post_id == post.id,
            ForumPost.status == "published",
        )
        .order_by(ForumPost.created_at.asc(), ForumPost.id.asc())
    ).scalars().all()
    author_names, group_names = _display_maps(db, [post, *replies])
    can_resolve = bool(
        ctx.user_id
        and (
            post.author_id == ctx.user_id
            or (
                post.group_id
                and (lambda g: g is not None and group_service.can_manage_group(ctx, g))(
                    db.get(ForumGroup, post.group_id)
                )
            )
        )
    )
    payload = _post_payload(post, author_names, group_names)
    payload["replies"] = [_post_payload(r, author_names, group_names) for r in replies]
    payload["can_resolve"] = can_resolve
    return payload
