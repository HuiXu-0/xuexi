"""论坛写接口：建小组、加小组、发帖、回帖。

## 为什么单独一个模块

`forum.py` 提供读接口（小组列表 / 帖子列表），本模块提供写接口 ——
与管理端 `admin.py`（动作）+ `admin_views.py`（读）是同一个分工。

## 词表（受控，前后端必须一致）

| 字段 | 取值 |
|---|---|
| `join_policy` | `open` 开放加入 / `approve` 需审批 / `course` 按课程开放 / `invite` 仅邀请 |
| `visibility` | `private` / `campus` / `members` / `public` |
| 成员 `role` | `owner` 创建者 / `co_manager` 共同管理员 / `member` 普通成员 |
| 帖子 `kind` | `question` 问题求助 / `discussion` 普通讨论 / `resource` 资源推荐 / `activity` 活动信息 |

**`join_policy` 之前前后端不一致**：前端创建表单用 `apply`，后端与教师端用
`approve`。本模块只认 `approve` —— 前端已同步（见 createSchemas.js）。

## 权限要点

- **建小组**：任何登录用户（设计书 §9.1「学习小组 · 学生或教师」）。
  创建后自动获得 `group_owner` 能力位，并把该小组写进它的 scope ——
  否则创建者管不了自己建的组。
- **改小组**：创建者，或被授予 `group_owner` 且范围含该小组的人。
- **加入小组**：按 `join_policy` 分流 ——
  `open` 直接进；`approve` 走申请（`forum_join_requests`）；
  `invite` 要邀请码；`course` 暂不支持自助加入，提示联系任课教师。
- **发帖**：`visibility=members` / `private` 的小组只允许成员发；
  `campus` / `public` 任何登录用户可发。

高影响动作一律写审计（设计书 §7.2.2）。
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.api.deps import DbSession, RequiredUser
from app.models.resources import ForumGroup, ForumGroupMember, ForumPost
from app.models.account_ops import UserPrivacySetting
from app.models.teacher_ops import ForumJoinRequest, TeacherNotice
from app.models.users import Role, ScopeGrant, User, UserCapability, UserRole
from app.core.errors import PermissionDenied
from app.services import group_service
from app.services.audit_service import record_audit
from app.services.group_service import GroupActionError
from app.services.notification_service import notify
from app.services.permission_service import require_permission

router = APIRouter(prefix="/api/forum", tags=["forum"])


# ══════════════════════════════════════════════════════════════
# 受控词表
# ══════════════════════════════════════════════════════════════
JOIN_POLICIES = ("open", "approve", "course", "invite")
VISIBILITIES = ("private", "campus", "members", "public")
POST_KINDS = ("question", "discussion", "resource", "activity")
MEMBER_ROLES = ("owner", "co_manager", "member")


def _require_login(ctx) -> None:
    if not ctx.is_authenticated:
        raise HTTPException(status_code=401, detail="请先登录")


def _require_permission(ctx, code: str, message: str) -> None:
    """权限码判定（设计书 §3.3 权限矩阵的原子化）。

    早前这些判定是硬判角色（`ctx.is_teacher` / `ctx.is_admin`）——
    权限码虽然定义了、也挂在角色上，但**一个调用点都没有**，
    整套码等于装饰品。管理员想给某个角色单独收掉「建小组」，
    得改代码而不是改配置。

    现在走权限码：管理员在后台调整角色的权限，接口立刻跟着变。
    """
    try:
        require_permission(ctx, code)
    except PermissionDenied as exc:
        raise HTTPException(status_code=403, detail=message) from exc


def _is_member(db: Session, group_id: str, user_id: str | None) -> bool:
    return group_service.is_group_member(db, group_id, user_id)


def _can_manage(db: Session, ctx, group: ForumGroup) -> bool:
    """能不能管理这个小组（创建者 / 管理员 / group_owner 范围含该组）。

    与教师端共用一套判定：学生组长同样是这里的管理者，不再绕道教师工作台。
    """
    return group_service.can_manage_group(ctx, group)


def _grant_group_owner(db: Session, user_id: str, group: ForumGroup) -> None:
    group_service.grant_group_owner(db, user_id, group)


# ══════════════════════════════════════════════════════════════
# ① 建小组
# ══════════════════════════════════════════════════════════════
class GroupCreate(BaseModel):
    """创建学习小组。"""

    title: str = Field(min_length=1, max_length=255)
    description: str = Field(default="", max_length=4000)
    goal: str = Field(default="", max_length=2000)
    category: str = Field(default="", max_length=64)
    tags: list[str] = Field(default_factory=list)
    join_policy: str = Field(default="approve")
    visibility: str = Field(default="campus")
    channels: list[dict[str, Any]] = Field(default_factory=list)
    rules: list[str] = Field(default_factory=list)


@router.post("/groups")
def create_group(payload: GroupCreate, ctx: RequiredUser, db: DbSession) -> dict[str, Any]:
    """创建学习小组。

    设计书 §9.1：学习小组的创建者是「学生或教师」—— 任何登录用户都能建。
    创建后自动成为该组的 owner，并获得只覆盖这一个小组的 `group_owner` 能力位。
    """
    _require_login(ctx)
    _require_permission(ctx, "group:create", "当前账号没有创建学习小组的权限")

    if not get_settings().local_mode and payload.join_policy in {"invite", "course"}:
        raise HTTPException(status_code=403, detail="试点仅支持开放加入或申请审批。")
    if payload.join_policy not in JOIN_POLICIES:
        raise HTTPException(
            status_code=400, detail=f"加入方式只能是 {' / '.join(JOIN_POLICIES)}"
        )
    if payload.visibility not in VISIBILITIES:
        raise HTTPException(
            status_code=400, detail=f"可见范围只能是 {' / '.join(VISIBILITIES)}"
        )
    if not get_settings().local_mode and payload.visibility in {"private", "members"} and payload.join_policy != "invite":
        # 试点未启用邀请：私密/仅成员可见若不能凭邀请进入，建出来就是无人能进的空组
        raise HTTPException(
            status_code=422,
            detail="私密或仅成员可见的小组只能凭邀请码加入；当前暂未启用邀请，请改用校内可见或公开。",
        )

    gid = f"fg_u_{uuid.uuid4().hex[:12]}"
    group = ForumGroup(
        id=gid,
        name=payload.title.strip(),
        description=payload.description.strip(),
        goal=payload.goal.strip(),
        tags=json.dumps([t for t in payload.tags if t], ensure_ascii=False),
        icon="i-users",
        scope_text=payload.description.strip(),
        creator_id=ctx.user_id,
        join_policy=payload.join_policy,
        visibility=payload.visibility,
        status="active",
        channels=json.dumps(
            payload.channels
            or [
                {"key": "notice", "enabled": True, "count": 0},
                {"key": "discussion", "enabled": True, "count": 0},
                {"key": "question", "enabled": True, "count": 0},
                {"key": "resource", "enabled": True, "count": 0},
            ],
            ensure_ascii=False,
        ),
        rules=json.dumps([r for r in payload.rules if r], ensure_ascii=False),
        member_count=1,
        created_at=datetime.now(),
        updated_at=datetime.now(),
    )
    if payload.join_policy == "invite":
        group.invite_code = uuid.uuid4().hex[:8]
    db.add(group)
    db.flush()

    db.add(
        ForumGroupMember(
            id=f"{gid}:{ctx.user_id}",
            group_id=gid,
            user_id=ctx.user_id,
            role="owner",
            joined_at=datetime.now(),
        )
    )
    db.flush()

    _grant_group_owner(db, ctx.user_id, group)
    db.flush()
    record_audit(
        db,
        actor_type="user",
        actor_id=ctx.user_id,
        action="forum.group_create",
        target_type="forum_group",
        target_id=gid,
        reason="创建学习小组",
        result=group.name,
    )

    return {
        "group_id": group.id,
        "name": group.name,
        "join_policy": group.join_policy,
        "visibility": group.visibility,
        "invite_code": group.invite_code,
        "member_count": group.member_count,
        "message": "小组已创建，你是该小组的管理者。",
    }


# ══════════════════════════════════════════════════════════════
# ② 编辑 / 归档小组
# ══════════════════════════════════════════════════════════════
class GroupUpdate(BaseModel):
    """修改小组信息。"""

    title: str | None = Field(default=None, max_length=255)
    description: str | None = Field(default=None, max_length=4000)
    goal: str | None = Field(default=None, max_length=2000)
    tags: list[str] | None = None
    visibility: str | None = None
    join_policy: str | None = None
    channels: list[dict[str, Any]] | None = None
    rules: list[str] | None = None
    status: str | None = None  # active / archived


class GroupNoticeCreate(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    body: str = Field(default="", max_length=10000)


@router.patch("/groups/{group_id}")
def update_group(
    group_id: str,
    payload: GroupUpdate,
    ctx: RequiredUser,
    db: DbSession,
) -> dict[str, Any]:
    """修改小组信息（创建者或被授权的 group_owner）。"""
    _require_login(ctx)

    group = db.get(ForumGroup, group_id)
    if group is None:
        raise HTTPException(status_code=404, detail="小组不存在")
    if not _can_manage(db, ctx, group):
        raise HTTPException(status_code=403, detail="只有小组管理者可以修改该小组")

    if not get_settings().local_mode and payload.join_policy in {"invite", "course"}:
        raise HTTPException(status_code=403, detail="试点仅支持开放加入或申请审批。")
    if payload.visibility is not None and payload.visibility not in VISIBILITIES:
        raise HTTPException(status_code=400, detail="可见范围取值不合法")
    if payload.join_policy is not None and payload.join_policy not in JOIN_POLICIES:
        raise HTTPException(status_code=400, detail="加入方式取值不合法")
    new_visibility = payload.visibility if payload.visibility is not None else group.visibility
    new_policy = payload.join_policy if payload.join_policy is not None else group.join_policy
    if not get_settings().local_mode and new_visibility in {"private", "members"} and new_policy != "invite":
        raise HTTPException(
            status_code=422,
            detail="私密或仅成员可见的小组只能凭邀请码加入；当前暂未启用邀请，请改用校内可见或公开。",
        )
    if new_policy == "approve" and not group_service.has_active_manager(db, group):
        raise HTTPException(
            status_code=409, detail="该小组没有有效的负责人，不能开启申请审批。请先移交负责人。"
        )
    if payload.visibility is not None:
        group.visibility = payload.visibility
    if payload.join_policy is not None:
        group.join_policy = payload.join_policy
    if payload.status is not None:
        if payload.status not in ("active", "archived"):
            raise HTTPException(status_code=400, detail="状态只能是 active / archived")
        group.status = payload.status
    if payload.title is not None:
        if not payload.title.strip():
            raise HTTPException(status_code=422, detail="小组名称不能为空")
        group.name = payload.title.strip()
    if payload.description is not None:
        group.description = payload.description.strip()
        group.scope_text = payload.description.strip()
    if payload.goal is not None:
        group.goal = payload.goal.strip()
    if payload.tags is not None:
        group.tags = json.dumps([t for t in payload.tags if t], ensure_ascii=False)
    if payload.channels is not None:
        group.channels = json.dumps(payload.channels, ensure_ascii=False)
    if payload.rules is not None:
        group.rules = json.dumps([r for r in payload.rules if r], ensure_ascii=False)

    group.updated_at = datetime.now()
    db.flush()
    record_audit(
        db,
        actor_type="user",
        actor_id=ctx.user_id,
        action="forum.group_update",
        target_type="forum_group",
        target_id=group_id,
        reason="修改小组信息",
        result=f"{group.name}（状态 {group.status}）",
    )

    return {
        "group_id": group.id,
        "name": group.name,
        "status": group.status,
        "visibility": group.visibility,
        "join_policy": group.join_policy,
        "applications_paused": bool(group.applications_paused),
        "message": "小组信息已保存。",
    }


@router.get("/groups/{group_id}/notices")
def list_group_notices(group_id: str, ctx: RequiredUser, db: DbSession) -> dict[str, Any]:
    _require_login(ctx)
    group = db.get(ForumGroup, group_id)
    if group is None:
        raise HTTPException(status_code=404, detail="小组不存在")
    if not _can_manage(db, ctx, group) and (
        group.status != "active" or not _is_member(db, group_id, ctx.user_id)
    ):
        raise HTTPException(status_code=403, detail="仅小组成员可查看公告")
    rows = db.execute(
        select(TeacherNotice)
        .where(TeacherNotice.group_id == group_id, TeacherNotice.state == "published",
               TeacherNotice.published_at <= datetime.now(),
               (TeacherNotice.expires_at.is_(None)) | (TeacherNotice.expires_at > datetime.now()))
        .order_by(TeacherNotice.published_at.desc())
    ).scalars().all()
    return {"items": [
        {
            "id": row.id, "title": row.title, "body": row.body or "",
            "pinned": bool(row.pinned), "state": row.state,
            "published_at": row.published_at.isoformat() if row.published_at else None,
        }
        for row in rows
    ]}


@router.post("/groups/{group_id}/notices", status_code=201)
def publish_group_notice(
    group_id: str, payload: GroupNoticeCreate, ctx: RequiredUser, db: DbSession
) -> dict[str, Any]:
    _require_login(ctx)
    group = db.get(ForumGroup, group_id)
    if group is None:
        raise HTTPException(status_code=404, detail="小组不存在")
    if not _can_manage(db, ctx, group):
        raise HTTPException(status_code=403, detail="只有小组管理者可以发布小组公告")
    if group.status != "active" or not payload.title.strip():
        raise HTTPException(status_code=422, detail="请在进行中的小组填写有效公告标题")
    row = TeacherNotice(
        id=f"notice_{uuid.uuid4().hex[:12]}",
        group_id=group_id,
        title=payload.title.strip(),
        body=payload.body.strip(),
        publisher=ctx.display_name or "小组管理者",
        publisher_unit=group.name,
        importance="normal",
        visibility=group.visibility,
        pinned=True,
        state="published",
        published_at=datetime.now().replace(microsecond=0),
        created_at=datetime.now(),
    )
    db.add(row)

    # 通知组内成员（设计书 §10.5）。发布者自己跳过 —— 公告本来就是他写的。
    member_ids = db.execute(
        select(ForumGroupMember.user_id).where(ForumGroupMember.group_id == group_id)
    ).scalars().all()
    for uid in member_ids:
        if uid == ctx.user_id:
            continue
        notify(
            db,
            user_id=uid,
            kind="group_notice",
            title="小组发布了新公告",
            body="",
            link=f"/forum?group={group_id}&notice={row.id}",
            ref_type="teacher_notice",
            ref_id=row.id,
            dedupe_key=f"group_notice:{row.id}",
        )

    record_audit(
        db, actor_type="user", actor_id=ctx.user_id, action="forum.group_notice_publish",
        target_type="teacher_notice", target_id=row.id, reason="发布小组置顶公告",
        result=f"{group.name}：{row.title}",
    )
    return {"id": row.id, "title": row.title, "pinned": True, "state": row.state}


# ══════════════════════════════════════════════════════════════
# ③ 加入小组
# ══════════════════════════════════════════════════════════════
class JoinRequestBody(BaseModel):
    """加入小组。"""

    invite_code: str = Field(default="", max_length=64)
    reason: str = Field(default="", max_length=1000)


def _join_directly(db: Session, ctx, group: ForumGroup) -> dict[str, Any]:
    """直接加入小组（开放加入 / 邀请码正确）。

    抽出来是因为两条路径的落库逻辑完全一样 ——
    早前 invite 分支只写了一半：邀请码校验通过后没走到这里，
    于是用对邀请码反而掉进了「提交申请」流程。
    """
    db.add(
        ForumGroupMember(
            id=f"{group.id}:{ctx.user_id}",
            group_id=group.id,
            user_id=ctx.user_id,
            role="member",
            joined_at=datetime.now(),
        )
    )
    group.member_count = (group.member_count or 0) + 1
    group.updated_at = datetime.now()
    db.flush()
    record_audit(
        db,
        actor_type="user",
        actor_id=ctx.user_id,
        action="forum.group_join",
        target_type="forum_group",
        target_id=group.id,
        reason="直接加入小组",
        result=f"{group.name}（成员数 {group.member_count}）",
    )
    return {
        "group_id": group.id,
        "status": "joined",
        "member_count": group.member_count,
        "message": f"已加入「{group.name}」。",
    }


@router.post("/groups/{group_id}/members")
def join_group(
    group_id: str,
    payload: JoinRequestBody,
    ctx: RequiredUser,
    db: DbSession,
) -> dict[str, Any]:
    """加入学习小组，按 `join_policy` 分流。

    - `open`    —— 直接加入
    - `approve` —— 提交申请，等管理者审批
    - `invite`  —— 需要邀请码
    - `course`  —— 暂不支持自助加入（提示联系任课教师）
    """
    _require_login(ctx)

    group = db.get(ForumGroup, group_id, with_for_update=True, populate_existing=True)
    if group is None:
        raise HTTPException(status_code=404, detail="小组不存在")
    if group.status != "active":
        raise HTTPException(status_code=409, detail="该小组已归档，无法加入")
    if group.visibility == "private" and group.join_policy != "invite":
        raise HTTPException(status_code=403, detail="私密小组不能自行加入")
    if group.join_policy == "approve" and group.applications_paused:
        raise HTTPException(status_code=409, detail="该小组已暂停接收新的加入申请，请稍后再试或联系小组负责人。")

    if db.scalar(select(ForumGroupMember).where(
        ForumGroupMember.group_id == group_id, ForumGroupMember.user_id == ctx.user_id
    ).with_for_update()):
        raise HTTPException(status_code=409, detail="你已经是该小组成员")

    # 已经有待处理的申请 → 不重复提交
    pending = db.execute(
        select(ForumJoinRequest).where(
            ForumJoinRequest.group_id == group_id,
            ForumJoinRequest.applicant_id == ctx.user_id,
            ForumJoinRequest.status == "pending",
        ).with_for_update()
    ).scalars().first()
    if pending is not None:
        raise HTTPException(status_code=409, detail="你已提交过加入申请，正在等待处理")

    if not get_settings().local_mode and group.join_policy not in {"open", "approve"}:
        raise HTTPException(status_code=403, detail="该加入方式暂未开放。")
    if group.join_policy == "open":
        return _join_directly(db, ctx, group)

    if group.join_policy == "invite":
        if not group.invite_code:
            raise HTTPException(status_code=409, detail="该小组未设置邀请码，请联系管理者")
        if payload.invite_code.strip() != group.invite_code:
            raise HTTPException(status_code=403, detail="邀请码不正确")
        # 邀请码对了就直接进 —— 邀请本身就是授权，不是申请
        return _join_directly(db, ctx, group)

    if group.join_policy == "course":
        raise HTTPException(
            status_code=409, detail="该小组按课程开放，请联系任课教师加入"
        )

    # approve：提交申请
    rid = f"jr_u_{uuid.uuid4().hex[:12]}"
    db.add(
        ForumJoinRequest(
            id=rid,
            group_id=group_id,
            applicant_id=ctx.user_id,
            applicant_name=ctx.display_name,
            reason=payload.reason.strip(),
            status="pending",
            created_at=datetime.now(),
        )
    )
    db.flush()
    record_audit(
        db,
        actor_type="user",
        actor_id=ctx.user_id,
        action="forum.group_join_request",
        target_type="forum_group",
        target_id=group_id,
        reason=payload.reason.strip() or "提交加入申请",
        result=f"{group.name} → pending",
    )

    return {
        "group_id": group_id,
        "request_id": rid,
        "status": "pending",
        "message": f"已提交加入「{group.name}」的申请，等待管理者审批。",
    }


@router.delete("/groups/{group_id}/members/me")
def leave_group(group_id: str, ctx: RequiredUser, db: DbSession) -> dict[str, Any]:
    """退出小组。"""
    _require_login(ctx)

    group = db.get(ForumGroup, group_id, with_for_update=True, populate_existing=True)
    if group is None:
        raise HTTPException(status_code=404, detail="小组不存在")

    member = db.execute(
        select(ForumGroupMember).where(
            ForumGroupMember.group_id == group_id,
            ForumGroupMember.user_id == ctx.user_id,
        ).with_for_update()
    ).scalars().first()
    if member is None:
        raise HTTPException(status_code=404, detail="你不是该小组成员")

    # 负责人不能直接退出；其他管理者退出前须确保小组仍留有管理者（见 group_service）
    try:
        return group_service.leave_group(db, ctx=ctx, group=group, member=member)
    except GroupActionError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.get("/groups/{group_id}/members")
def list_members(group_id: str, ctx: RequiredUser, db: DbSession) -> dict[str, Any]:
    """小组成员列表。"""
    _require_login(ctx)

    group = db.get(ForumGroup, group_id)
    if group is None:
        raise HTTPException(status_code=404, detail="小组不存在")

    if not _can_manage(db, ctx, group) and not _is_member(db, group_id, ctx.user_id):
        raise HTTPException(status_code=403, detail="仅成员可查看名单")
    rows = db.execute(
        select(ForumGroupMember, User)
        .join(User, User.id == ForumGroupMember.user_id)
        .where(ForumGroupMember.group_id == group_id)
        .order_by(ForumGroupMember.joined_at.asc())
    ).all()

    # 隐私设置（M16）：关闭「在成员列表显示」的成员显示为「匿名成员」。
    member_ids = [m.user_id for m, _u in rows]
    hidden: set[str] = set()
    if member_ids:
        priv_rows = db.execute(
            select(UserPrivacySetting).where(UserPrivacySetting.user_id.in_(member_ids))
        ).scalars().all()
        hidden = {p.user_id for p in priv_rows if not p.show_in_member_list}

    return {
        "total": len(rows),
        "group": {"id": group.id, "name": group.name},
        "items": [
            {
                "user_id": m.user_id,
                "display_name": "匿名成员" if m.user_id in hidden else u.display_name,
                "role": m.role,
                "joined_at": m.joined_at.isoformat() if m.joined_at else None,
            }
            for m, u in rows
        ],
    }


# ══════════════════════════════════════════════════════════════
# ③-b 我的小组与组内审批（学生组长可自行处理本组申请，不依赖教师工作台）
# ══════════════════════════════════════════════════════════════
def _json_array(raw: str | None) -> list[Any]:
    if not raw:
        return []
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        return []
    return value if isinstance(value, list) else []


def _teacher_creator_ids(db: Session, creator_ids: list[str]) -> set[str]:
    ids = [c for c in creator_ids if c]
    if not ids:
        return set()
    return set(
        db.scalars(
            select(UserRole.user_id)
            .join(Role, Role.id == UserRole.role_id)
            .where(UserRole.user_id.in_(ids), Role.code == "teacher")
        ).all()
    )


def _pending_counts(db: Session, group_ids: list[str]) -> dict[str, int]:
    if not group_ids:
        return {}
    rows = db.execute(
        select(ForumJoinRequest.group_id, func.count())
        .where(
            ForumJoinRequest.group_id.in_(group_ids),
            ForumJoinRequest.status == "pending",
        )
        .group_by(ForumJoinRequest.group_id)
    ).all()
    return {gid: count for gid, count in rows}


def _group_card(
    ctx,
    g: ForumGroup,
    *,
    membership: str,
    teacher_creator: bool,
    my_role: str,
    can_manage: bool,
    pending_count: int = 0,
) -> dict[str, Any]:
    """「我的小组」卡片：与发现列表同名字段 + 本人关系与管理信息。"""
    can_leave = (
        membership == "joined"
        and g.creator_id != ctx.user_id
        and my_role != "owner"
    )
    return {
        "group_id": g.id,
        "name": g.name,
        "description": g.description or "",
        "goal": g.goal or "",
        "creator_id": g.creator_id,
        "teacher_created": teacher_creator,
        "membership": membership,
        "my_role": my_role,
        "can_manage": can_manage,
        "can_leave": can_leave,
        "pending_count": pending_count,
        "applications_paused": bool(g.applications_paused),
        "status": g.status,
        "join_policy": g.join_policy,
        "visibility": g.visibility,
        "channels": _json_array(g.channels),
        "rules": _json_array(g.rules),
        "member_count": g.member_count,
        "created_at": g.created_at.isoformat() if g.created_at else None,
    }


@router.get("/groups/mine")
def my_groups(
    ctx: RequiredUser,
    db: DbSession,
    relation: str = Query("joined"),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
) -> dict[str, Any]:
    """我的小组：按「已加入 / 申请中 / 我管理」独立查询，不受发现列表排名影响。

    同一个人可以在多个筛选里看到同一小组（例如既是成员又是管理者），
    各筛选独立分页；发现列表按人数排序只影响发现，不影响这里。
    """
    _require_login(ctx)
    if relation not in ("joined", "pending", "managing"):
        raise HTTPException(status_code=400, detail="relation 只能是 joined / pending / managing")

    if relation == "pending":
        reqs = db.execute(
            select(ForumJoinRequest)
            .where(
                ForumJoinRequest.applicant_id == ctx.user_id,
                ForumJoinRequest.status == "pending",
            )
            .order_by(ForumJoinRequest.created_at.desc())
        ).scalars().all()
        group_ids = list(dict.fromkeys(r.group_id for r in reqs))
        groups = {
            g.id: g
            for g in db.execute(select(ForumGroup).where(ForumGroup.id.in_(group_ids))).scalars().all()
        } if group_ids else {}
        ordered = [groups[gid] for gid in group_ids if gid in groups]
        total = len(ordered)
        page = ordered[offset: offset + limit]
        teacher_ids = _teacher_creator_ids(db, [g.creator_id for g in page if g.creator_id])
        items = [
            _group_card(
                ctx, g,
                membership="pending", teacher_creator=g.creator_id in teacher_ids,
                my_role="", can_manage=False, pending_count=0,
            )
            for g in page
        ]
        return {"relation": relation, "total": total, "limit": limit, "offset": offset, "items": items}

    if relation == "managing":
        scope_ids = ctx.capability_scope("group_owner").get("group_ids") or []
        roles = {
            m.group_id: m.role
            for m in db.execute(
                select(ForumGroupMember).where(ForumGroupMember.user_id == ctx.user_id)
            ).scalars().all()
        }
        managed_member_ids = [gid for gid, role in roles.items() if role in ("owner", "co_manager")]
        cond = [ForumGroup.creator_id == ctx.user_id, ForumGroup.id.in_(scope_ids)]
        if managed_member_ids:
            cond.append(ForumGroup.id.in_(managed_member_ids))
        rows = db.execute(
            select(ForumGroup).where(or_(*cond)).order_by(ForumGroup.created_at.desc())
        ).scalars().all()
        # 只保留当前确实能管的（能力位可能已被收回）
        rows = [g for g in rows if group_service.can_manage_group(ctx, g)]
        total = len(rows)
        page = rows[offset: offset + limit]
        teacher_ids = _teacher_creator_ids(db, [g.creator_id for g in page if g.creator_id])
        counts = _pending_counts(db, [g.id for g in page])
        items = [
            _group_card(
                ctx, g,
                membership="joined",
                teacher_creator=g.creator_id in teacher_ids,
                my_role=roles.get(g.id) or ("owner" if g.creator_id == ctx.user_id else "manager"),
                can_manage=True,
                pending_count=counts.get(g.id, 0),
            )
            for g in page
        ]
        return {"relation": relation, "total": total, "limit": limit, "offset": offset, "items": items}

    # joined
    roles = {
        m.group_id: m.role
        for m in db.execute(
            select(ForumGroupMember).where(ForumGroupMember.user_id == ctx.user_id)
        ).scalars().all()
    }
    cond = [ForumGroup.id.in_(list(roles.keys()))] if roles else []
    cond.append(ForumGroup.creator_id == ctx.user_id)
    rows = db.execute(
        select(ForumGroup).where(or_(*cond)).order_by(ForumGroup.created_at.desc())
    ).scalars().all()
    # 建组时必写成员行；老数据若缺成员行，创建者仍按 owner 展示
    for g in rows:
        if g.id not in roles and g.creator_id == ctx.user_id:
            roles[g.id] = "owner"
    total = len(rows)
    page = rows[offset: offset + limit]
    teacher_ids = _teacher_creator_ids(db, [g.creator_id for g in page if g.creator_id])
    counts = _pending_counts(db, [g.id for g in page])
    items = []
    for g in page:
        manages = group_service.can_manage_group(ctx, g)
        items.append(
            _group_card(
                ctx, g,
                membership="joined",
                teacher_creator=g.creator_id in teacher_ids,
                my_role=roles.get(g.id, "member"),
                can_manage=manages,
                pending_count=counts.get(g.id, 0) if manages else 0,
            )
        )
    return {"relation": relation, "total": total, "limit": limit, "offset": offset, "items": items}


@router.get("/groups/{group_id}/requests")
def list_group_requests(
    group_id: str, ctx: RequiredUser, db: DbSession, status: str | None = None
) -> dict[str, Any]:
    """本组加入申请列表（本组负责人/教师/管理员可见；普通成员不可见）。"""
    _require_login(ctx)
    group = db.get(ForumGroup, group_id)
    if group is None:
        raise HTTPException(status_code=404, detail="小组不存在")
    if not _can_manage(db, ctx, group):
        raise HTTPException(status_code=403, detail="只有小组管理者可以查看加入申请")
    rows = group_service.list_join_requests(db, group_id, status)
    return {
        "total": len(rows),
        "group": {"id": group.id, "title": group.name},
        "items": [group_service.join_request_payload(r, group) for r in rows],
    }


class JoinRequestDecision(BaseModel):
    """组内加入申请的处置。"""

    approved: bool
    reason: str = Field(default="", max_length=1000)


@router.post("/groups/{group_id}/requests/{request_id}/handle")
def handle_group_request(
    group_id: str,
    request_id: str,
    payload: JoinRequestDecision,
    ctx: RequiredUser,
    db: DbSession,
) -> dict[str, Any]:
    """本组负责人处理加入申请（与教师端共用同一审批事务）。"""
    _require_login(ctx)
    group = db.get(ForumGroup, group_id, with_for_update=True, populate_existing=True)
    if group is None:
        raise HTTPException(status_code=404, detail="小组不存在")
    if not _can_manage(db, ctx, group):
        raise HTTPException(status_code=403, detail="无权处理该小组的申请")
    req = db.get(ForumJoinRequest, request_id, with_for_update=True, populate_existing=True)
    try:
        return group_service.handle_join_request(
            db, ctx=ctx, group=group, req=req,
            approved=payload.approved, reason=payload.reason,
        )
    except GroupActionError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


class ApplicationsPauseBody(BaseModel):
    """暂停 / 恢复接收加入申请。"""

    paused: bool
    reason: str = Field(default="", max_length=500)


@router.post("/groups/{group_id}/applications-pause")
def pause_group_applications(
    group_id: str, payload: ApplicationsPauseBody, ctx: RequiredUser, db: DbSession
) -> dict[str, Any]:
    _require_login(ctx)
    group = db.get(ForumGroup, group_id, with_for_update=True, populate_existing=True)
    if group is None:
        raise HTTPException(status_code=404, detail="小组不存在")
    try:
        return group_service.set_applications_paused(
            db, ctx=ctx, group=group, paused=payload.paused, reason=payload.reason
        )
    except GroupActionError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


class TransferOwnerBody(BaseModel):
    """移交小组负责人。"""

    user_id: str = Field(min_length=1, max_length=64)


@router.post("/groups/{group_id}/transfer")
def transfer_group_owner(
    group_id: str, payload: TransferOwnerBody, ctx: RequiredUser, db: DbSession
) -> dict[str, Any]:
    _require_login(ctx)
    group = db.get(ForumGroup, group_id, with_for_update=True, populate_existing=True)
    if group is None:
        raise HTTPException(status_code=404, detail="小组不存在")
    try:
        return group_service.transfer_group_owner(
            db, ctx=ctx, group=group, new_owner_id=payload.user_id
        )
    except GroupActionError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


# ══════════════════════════════════════════════════════════════
# ④ 发帖 / 回帖
# ══════════════════════════════════════════════════════════════
class PostCreate(BaseModel):
    """发布论坛帖子。"""

    title: str = Field(min_length=1, max_length=255)
    body: str = Field(min_length=1, max_length=20000)
    group_id: str | None = Field(default=None, max_length=64)
    kind: str = Field(default="discussion")


def _check_post_permission(db: Session, ctx, group: ForumGroup | None) -> None:
    """能不能在这个小组发帖。"""
    if group is None:
        return  # 站内讨论区，登录即可
    if group.visibility in ("public", "campus"):
        return
    # members / private：必须是成员
    if not _is_member(db, group.id, ctx.user_id):
        raise HTTPException(
            status_code=403, detail="该小组仅成员可发帖，请先加入小组"
        )


@router.post("/posts")
def create_post(payload: PostCreate, ctx: RequiredUser, db: DbSession) -> dict[str, Any]:
    """发布论坛帖子。"""
    _require_login(ctx)

    settings = get_settings()
    if not settings.feature_forum_discussion or not settings.local_mode:
        raise HTTPException(status_code=403, detail="试点期间暂不开放发帖和回复。")
    if payload.kind not in POST_KINDS:
        raise HTTPException(status_code=400, detail=f"内容类型只能是 {' / '.join(POST_KINDS)}")

    group = None
    if payload.group_id:
        group = db.get(ForumGroup, payload.group_id)
        if group is None:
            raise HTTPException(status_code=404, detail="小组不存在")
        if group.status != "active":
            raise HTTPException(status_code=409, detail="该小组已归档，无法发帖")
    _check_post_permission(db, ctx, group)

    pid = f"fp_u_{uuid.uuid4().hex[:12]}"
    post = ForumPost(
        id=pid,
        group_id=payload.group_id or None,
        author_id=ctx.user_id,
        title=payload.title.strip(),
        body=payload.body.strip(),
        kind=payload.kind,
        status="published",
        created_at=datetime.now(),
    )
    db.add(post)
    db.flush()
    record_audit(
        db,
        actor_type="user",
        actor_id=ctx.user_id,
        action="forum.post_create",
        target_type="forum_post",
        target_id=pid,
        reason=payload.kind,
        result=post.title,
    )

    return {
        "post_id": post.id,
        "group_id": post.group_id,
        "title": post.title,
        "kind": post.kind,
        "status": post.status,
        "created_at": post.created_at.isoformat(),
        "message": "讨论已发布。",
    }


class ReplyCreate(BaseModel):
    """回复帖子。"""

    body: str = Field(min_length=1, max_length=20000)


@router.post("/posts/{post_id}/replies")
def reply_post(
    post_id: str,
    payload: ReplyCreate,
    ctx: RequiredUser,
    db: DbSession,
) -> dict[str, Any]:
    """回复一个帖子。"""
    _require_login(ctx)

    settings = get_settings()
    if not settings.feature_forum_discussion or not settings.local_mode:
        raise HTTPException(status_code=403, detail="试点期间暂不开放发帖和回复。")
    parent = db.get(ForumPost, post_id)
    if parent is None:
        raise HTTPException(status_code=404, detail="帖子不存在")
    if parent.status != "published":
        raise HTTPException(status_code=409, detail="该帖子已不可回复")

    group = None
    if parent.group_id:
        group = db.get(ForumGroup, parent.group_id)
        if group is None or group.status != "active":
            raise HTTPException(status_code=409, detail="该组已不可回复")
    _check_post_permission(db, ctx, group)

    rid = f"fp_u_{uuid.uuid4().hex[:12]}"
    reply = ForumPost(
        id=rid,
        group_id=parent.group_id,
        parent_post_id=parent.id,
        author_id=ctx.user_id,
        title=parent.title,
        body=payload.body.strip(),
        kind=parent.kind,
        status="published",
        created_at=datetime.now(),
    )
    db.add(reply)
    db.flush()
    # 回复通知楼主（不给自己发）；链接带帖子编号，点击直达该帖
    if parent.author_id and parent.author_id != ctx.user_id and parent.parent_post_id is None:
        group_part = f"group={parent.group_id}&" if parent.group_id else ""
        notify(
            db,
            user_id=parent.author_id,
            kind="forum_reply",
            title="你的帖子有新回复",
            body="",
            link=f"/forum?{group_part}post={parent.id}",
            ref_type="forum_post",
            ref_id=parent.id,
            dedupe_key=f"forum_reply:{reply.id}",
        )
    record_audit(
        db,
        actor_type="user",
        actor_id=ctx.user_id,
        action="forum.post_reply",
        target_type="forum_post",
        target_id=parent.id,
        reason="回复帖子",
        result=reply.id,
    )

    return {
        "post_id": reply.id,
        "parent_post_id": parent.id,
        "group_id": reply.group_id,
        "created_at": reply.created_at.isoformat(),
        "message": "回复已发布。",
    }


class ResolveBody(BaseModel):
    """标记问题求助帖是否已解决。"""

    resolved: bool = True


@router.post("/posts/{post_id}/resolve")
def resolve_post(
    post_id: str,
    payload: ResolveBody,
    ctx: RequiredUser,
    db: DbSession,
) -> dict[str, Any]:
    """标记/取消「已解决」：仅楼主或本组管理者可操作。"""
    _require_login(ctx)
    post = db.get(ForumPost, post_id)
    if post is None or post.parent_post_id is not None:
        raise HTTPException(status_code=404, detail="帖子不存在")
    if post.status not in ("published", "review"):
        raise HTTPException(status_code=409, detail="该帖子当前不可标记")

    allowed = post.author_id == ctx.user_id
    group = db.get(ForumGroup, post.group_id) if post.group_id else None
    if not allowed and group is not None and _can_manage(db, ctx, group):
        allowed = True
    if not allowed:
        raise HTTPException(status_code=403, detail="只有楼主或本组管理者可以标记解决状态")

    post.resolved = bool(payload.resolved)
    post.version = (post.version or 1) + 1
    record_audit(
        db,
        actor_type="user",
        actor_id=ctx.user_id,
        action="forum.post_resolve",
        target_type="forum_post",
        target_id=post.id,
        reason="标记已解决" if payload.resolved else "取消已解决",
        result=post.title,
    )
    db.refresh(post)
    return {
        "post_id": post.id,
        "resolved": bool(post.resolved),
        "version": post.version,
        "message": "已标记为已解决。" if payload.resolved else "已恢复为未解决。",
    }
