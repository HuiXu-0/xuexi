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
from typing import Any

from fastapi import APIRouter, Query
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.api.deps import CurrentUser, DbSession
from app.models.resources import ForumGroup, ForumGroupMember, ForumPost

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


def _visible_to(ctx) -> tuple[str, ...]:
    """当前身份能看到的可见范围。"""
    if ctx.is_admin:
        return ("public", "campus", "members")
    if ctx.user_id:
        return ("public", "campus", "members")
    return _PUBLIC_VISIBILITIES


@router.get("/groups")
def list_groups(ctx: CurrentUser, db: DbSession) -> dict[str, Any]:
    """学习小组列表。"""
    visibilities = _visible_to(ctx)
    query = (
        select(ForumGroup)
        .where(
            ForumGroup.visibility.in_(visibilities),
            ForumGroup.status == "active",
        )
        .order_by(ForumGroup.member_count.desc(), ForumGroup.created_at.desc())
        .limit(100)
    )

    if ctx.user_id:
        # `private` 的小组只有成员能看到。
        #
        # 早前只按 visibility 过滤（public/campus/members），于是连
        # **创建者自己**都看不到自己建的小组 —— 小组凭空从列表里消失，
        # 用户会以为没建成功。
        member_groups = select(ForumGroupMember.group_id).where(
            ForumGroupMember.user_id == ctx.user_id
        )
        query = query.where(
            or_(ForumGroup.visibility != "private", ForumGroup.id.in_(member_groups))
        )

    rows = db.execute(query).scalars().all()

    items = [
        {
            "group_id": g.id,
            "name": g.name,
            "description": g.description or "",
            "creator_id": g.creator_id,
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
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> dict[str, Any]:
    """帖子列表。只返回已发布的。"""
    query = select(ForumPost).where(ForumPost.status == "published")
    count_query = select(func.count(ForumPost.id)).where(ForumPost.status == "published")
    if group_id:
        query = query.where(ForumPost.group_id == group_id)
        count_query = count_query.where(ForumPost.group_id == group_id)

    total = db.execute(count_query).scalar_one()

    rows = db.execute(
        query.order_by(ForumPost.created_at.desc()).limit(limit).offset(offset)
    ).scalars().all()

    items = [
        {
            "post_id": p.id,
            "group_id": p.group_id,
            "parent_post_id": p.parent_post_id,
            "author_id": p.author_id,
            "title": p.title,
            "body": p.body,
            "kind": p.kind,
            "status": p.status,
            "created_at": p.created_at.isoformat() if p.created_at else None,
        }
        for p in rows
    ]
    return {"total": total, "items": items, "limit": limit, "offset": offset}
