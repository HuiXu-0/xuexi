"""学习小组协作服务：审批事务、负责人交接、暂停接收申请。

## 为什么必须抽到服务层

入组申请此前**只有教师端**一个处理入口（`/api/teacher/groups/.../handle`），
判定条件是「教师身份 + group:manage + 归属」。但建组时任何登录用户（含学生）
都会成为该组负责人并拿到 `group_owner` 能力位 —— 也就是说：

- 学生建的「申请加入」小组，**学生组长自己批不了**；
- 只有教师端那条路能批，于是学生必须去找老师代办；
- 而教师端入口又要求 `ctx.is_teacher`，学生根本进不去。

结果就是「申请加入」的学生小组永远停在「等待审批」，无人能处理。

现在把同一套审批规则抽到这里，教师工作台与新的组内申请入口**共用**：

- 能不能管这个组：创建者 / 管理员 / `group_owner` 范围含该组（`can_manage_group`）；
- 审批必须属于当前组且仍在等待处理，处理时再次核对小组状态与申请人账号；
- 审批状态、成员关系、人数、审计、结果通知**同一事务提交**（`build_audit_event` 不单独 commit）；
- 重复点击或两人同时处理：后到者读到已处理结果，不会重复入组/重复通知；
- 唯一负责人离组前必须交接（`transfer_group_owner`），可先暂停接收新申请
  （`set_applications_paused`），存量申请始终有负责人处理。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.resources import ForumGroup, ForumGroupMember
from app.models.teacher_ops import ForumJoinRequest
from app.models.users import ScopeGrant, User, UserCapability
from app.services.audit_service import build_audit_event
from app.services.notification_service import notify


class GroupActionError(Exception):
    """小组动作的业务错误（API 层转成对应 HTTP 状态码）。"""

    def __init__(self, detail: str, status_code: int = 409):
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code


# ══════════════════════════════════════════════════════════════
# 权限与关系
# ══════════════════════════════════════════════════════════════
def member_row(db: Session, group_id: str, user_id: str | None) -> ForumGroupMember | None:
    if not user_id:
        return None
    return db.execute(
        select(ForumGroupMember).where(
            ForumGroupMember.group_id == group_id,
            ForumGroupMember.user_id == user_id,
        )
    ).scalars().first()


def is_group_member(db: Session, group_id: str, user_id: str | None) -> bool:
    return member_row(db, group_id, user_id) is not None


def can_manage_group(ctx, group: ForumGroup) -> bool:
    """能不能管理这个小组：创建者 / 管理员 / group_owner 范围含该组。"""
    if not getattr(ctx, "is_authenticated", False):
        return False
    if ctx.is_admin:
        return True
    if group.creator_id and group.creator_id == ctx.user_id:
        return True
    scope = ctx.capability_scope("group_owner")
    return group.id in (scope.get("group_ids") or [])


def active_manager_ids(db: Session, group: ForumGroup) -> set[str]:
    """当前仍然有效的管理者（账号状态正常）。

    包括：创建者、成员表里的 owner / co_manager、能力位范围覆盖该组的用户。
    用来防止「唯一负责人带着待办离组」后小组无人审批。
    """
    ids: set[str] = set()

    def _active(uid: str | None) -> str | None:
        if not uid or uid in ids:
            return uid if uid in ids else None
        user = db.get(User, uid)
        if user is not None and user.status == "active":
            ids.add(uid)
            return uid
        return None

    _active(group.creator_id)
    rows = db.execute(
        select(ForumGroupMember).where(
            ForumGroupMember.group_id == group.id,
            ForumGroupMember.role.in_(("owner", "co_manager")),
        )
    ).scalars().all()
    for m in rows:
        _active(m.user_id)

    caps = db.execute(
        select(UserCapability).where(
            UserCapability.code == "group_owner",
            UserCapability.revoked_at.is_(None),
        )
    ).scalars().all()
    for cap in caps:
        sg = db.get(ScopeGrant, cap.scope_grant_id) if cap.scope_grant_id else None
        if sg is None:
            continue
        if group.id in [t for t in (sg.group_ids or "").split(",") if t]:
            _active(cap.user_id)
    return ids


def has_active_manager(db: Session, group: ForumGroup) -> bool:
    return bool(active_manager_ids(db, group))


def pending_request_count(db: Session, group_id: str) -> int:
    rows = db.execute(
        select(ForumJoinRequest.id).where(
            ForumJoinRequest.group_id == group_id,
            ForumJoinRequest.status == "pending",
        )
    ).all()
    return len(rows)


# ══════════════════════════════════════════════════════════════
# 能力位
# ══════════════════════════════════════════════════════════════
def grant_group_owner(db: Session, user_id: str, group: ForumGroup) -> None:
    """给负责人授予 `group_owner` 能力位，范围限定在这个小组。

    能力位是「角色 + 能力」的组合，`group_owner` 不带范围就等于
    「能管所有小组」—— 那不是授权，是管理员。
    """
    sg_id = f"sg_group_{group.id}"
    sg = db.get(ScopeGrant, sg_id)
    if sg is None:
        sg = ScopeGrant(
            id=sg_id,
            label=f"小组「{group.name}」管理范围",
            resource_types="",
            subject_ids="",
            group_ids=group.id,
            note="创建者/负责人自动获得该小组的管理范围",
        )
        db.add(sg)
        db.flush()

    cap = db.execute(
        select(UserCapability).where(
            UserCapability.user_id == user_id,
            UserCapability.code == "group_owner",
            UserCapability.revoked_at.is_(None),
        )
    ).scalars().first()

    if cap is None:
        db.add(
            UserCapability(
                id=f"cap_{user_id}_group_owner_{group.id}"[:64],
                user_id=user_id,
                code="group_owner",
                scope_grant_id=sg.id,
                granted_by=user_id,
                granted_at=datetime.now(),
            )
        )
    else:
        # 已有 group_owner：把新小组并进它的范围
        ids = [t for t in (cap.scope_grant.group_ids or "").split(",") if t]
        if group.id not in ids:
            ids.append(group.id)
            cap.scope_grant.group_ids = ",".join(ids)
    db.flush()


def revoke_group_owner(db: Session, user_id: str, group_id: str) -> None:
    """收回某人对某个小组的管理范围（负责人交接后调用）。"""
    cap = db.execute(
        select(UserCapability).where(
            UserCapability.user_id == user_id,
            UserCapability.code == "group_owner",
            UserCapability.revoked_at.is_(None),
        )
    ).scalars().first()
    if cap is None or not cap.scope_grant_id:
        return
    sg = db.get(ScopeGrant, cap.scope_grant_id)
    if sg is None:
        return
    ids = [t for t in (sg.group_ids or "").split(",") if t and t != group_id]
    sg.group_ids = ",".join(ids)
    if not ids:
        # 范围空了，能力位等于没有 —— 不能留下「能管所有小组」的空范围
        db.delete(cap)
    db.flush()


# ══════════════════════════════════════════════════════════════
# 加入申请：查看与处理
# ══════════════════════════════════════════════════════════════
def list_join_requests(
    db: Session, group_id: str, status: str | None = None
) -> list[ForumJoinRequest]:
    stmt = select(ForumJoinRequest).where(ForumJoinRequest.group_id == group_id)
    if status:
        stmt = stmt.where(ForumJoinRequest.status == status)
    return list(
        db.execute(stmt.order_by(ForumJoinRequest.created_at.desc())).scalars().all()
    )


def join_request_payload(req: ForumJoinRequest, group: ForumGroup) -> dict[str, Any]:
    """申请的统一展示形状（教师端与组内审批共用）。"""
    return {
        "id": req.id,
        "groupId": req.group_id,
        "groupTitle": group.name,
        "applicant": req.applicant_name or "匿名同学",
        "reason": req.reason or "",
        "appliedAt": req.created_at.strftime("%Y-%m-%d") if req.created_at else None,
        "status": req.status,
    }


def handle_join_request(
    db: Session,
    *,
    ctx,
    group: ForumGroup,
    req: ForumJoinRequest | None,
    approved: bool,
    reason: str = "",
) -> dict[str, Any]:
    """处理一条加入申请：批准或拒绝（教师端与组内审批共用）。

    调用方需已锁定 `group` 与 `req` 行（`with_for_update`）并完成
    「能不能管这个组」的判定。这里负责：

    1. 申请必须属于当前组且仍是 pending —— 重复点击/并发处理时后到者拿到 409；
    2. 批准时再次核对小组状态、申请人账号，已有成员关系不重复入组/不重复加人数；
    3. 申请状态、成员关系、人数、结果通知、审计**同一次 commit** 提交，失败一起回滚。
    """
    if req is None or req.group_id != group.id:
        raise GroupActionError("申请不存在", 404)
    if req.status != "pending":
        raise GroupActionError(f"该申请已被处理（当前状态 {req.status}）", 409)

    now = datetime.now()
    applicant_name = req.applicant_name or "匿名同学"

    if approved:
        if group.status != "active":
            raise GroupActionError("小组已归档，不能批准加入。", 409)
        applicant = db.get(User, req.applicant_id) if req.applicant_id else None
        if not applicant or applicant.status != "active":
            raise GroupActionError("申请未关联有效账号，请联系申请人重新提交。", 409)
        existing = db.execute(
            select(ForumGroupMember)
            .where(
                ForumGroupMember.group_id == group.id,
                ForumGroupMember.user_id == applicant.id,
            )
            .with_for_update()
        ).scalars().first()
        if existing is None:
            db.add(
                ForumGroupMember(
                    id=f"{group.id}:{applicant.id}",
                    group_id=group.id,
                    user_id=applicant.id,
                    role="member",
                    joined_at=now,
                )
            )
            group.member_count = (group.member_count or 0) + 1

    req.status = "approved" if approved else "rejected"
    req.handled_by = ctx.user_id
    req.handled_at = now

    # 通知申请人处理结果（设计书 §10.5）；dedupe 按申请记录，重试不重复发。
    notify(
        db,
        user_id=req.applicant_id,
        kind="join_request_result",
        title=f"加入「{group.name}」的申请{'已通过' if approved else '未通过'}",
        body=(reason or "").strip()
        or (
            "审批通过，可以进入小组查看公告与讨论。"
            if approved
            else "本次申请未通过。"
        ),
        link=f"/forum?group={group.id}" if approved else "/forum",
        ref_type="forum_group",
        ref_id=group.id,
        dedupe_key=f"join_request:{req.id}",
    )

    # 审计与业务结果同事务提交（build_audit_event 不单独 commit）
    build_audit_event(
        db,
        actor_type="user",
        actor_id=ctx.user_id,
        action="group.join_request_handle",
        target_type="forum_group",
        target_id=group.id,
        reason=(reason or "").strip() or "未填写理由",
        result=f"{applicant_name} → {req.status}",
    )
    try:
        db.commit()
    except Exception:
        db.rollback()
        raise

    return {
        "id": req.id,
        "status": req.status,
        "member_count": group.member_count,
        "message": "已批准加入申请。" if approved else "已拒绝该申请。",
    }


# ══════════════════════════════════════════════════════════════
# 负责人交接 / 暂停接收申请 / 退出
# ══════════════════════════════════════════════════════════════
def transfer_group_owner(
    db: Session, *, ctx, group: ForumGroup, new_owner_id: str
) -> dict[str, Any]:
    """把小组负责人移交给另一名有效成员。

    规则：只有现任负责人（创建者）或管理员可以发起；接手人必须是该组的
    有效成员且账号正常；交接后新负责人拿到 `group_owner` 范围，
    原负责人失去该组的管理范围（除非他仍是其他组的负责人）。
    """
    if group.status != "active":
        raise GroupActionError("小组已归档，不能交接负责人。", 409)
    if not ctx.is_admin and group.creator_id != ctx.user_id:
        raise GroupActionError("只有小组负责人可以移交负责人。", 403)
    new_owner_id = (new_owner_id or "").strip()
    if not new_owner_id:
        raise GroupActionError("请选择接手负责人的成员。", 400)
    if new_owner_id == group.creator_id:
        raise GroupActionError("该成员已经是小组负责人。", 409)

    new_user = db.get(User, new_owner_id)
    if new_user is None or new_user.status != "active":
        raise GroupActionError("接手人账号不可用，请选择其他成员。", 409)
    new_member = db.execute(
        select(ForumGroupMember)
        .where(
            ForumGroupMember.group_id == group.id,
            ForumGroupMember.user_id == new_owner_id,
        )
        .with_for_update()
    ).scalars().first()
    if new_member is None:
        raise GroupActionError("只能把负责人移交给本小组成员。", 409)

    old_owner_id = group.creator_id
    old_member = member_row(db, group.id, old_owner_id)
    if old_member is not None:
        old_member.role = "member"
    new_member.role = "owner"
    group.creator_id = new_owner_id
    group.updated_at = datetime.now()

    grant_group_owner(db, new_owner_id, group)
    if old_owner_id and old_owner_id != new_owner_id:
        revoke_group_owner(db, old_owner_id, group.id)

    build_audit_event(
        db,
        actor_type="user",
        actor_id=ctx.user_id,
        action="forum.group_transfer_owner",
        target_type="forum_group",
        target_id=group.id,
        reason="移交小组负责人",
        result=f"{old_owner_id or '-'} → {new_owner_id}",
    )
    try:
        db.commit()
    except Exception:
        db.rollback()
        raise
    return {
        "group_id": group.id,
        "owner_id": new_owner_id,
        "message": f"已把负责人移交给「{new_user.display_name}」。",
    }


def set_applications_paused(
    db: Session, *, ctx, group: ForumGroup, paused: bool, reason: str = ""
) -> dict[str, Any]:
    """暂停 / 恢复接收新的加入申请（存量申请仍可处理）。"""
    if not can_manage_group(ctx, group):
        raise GroupActionError("只有小组管理者可以修改申请设置。", 403)
    if group.status != "active":
        raise GroupActionError("小组已归档，无法修改申请设置。", 409)
    group.applications_paused = bool(paused)
    group.updated_at = datetime.now()
    build_audit_event(
        db,
        actor_type="user",
        actor_id=ctx.user_id,
        action="forum.group_applications_pause",
        target_type="forum_group",
        target_id=group.id,
        reason=(reason or "").strip() or ("暂停接收加入申请" if paused else "恢复接收加入申请"),
        result=f"applications_paused={bool(paused)}",
    )
    try:
        db.commit()
    except Exception:
        db.rollback()
        raise
    return {
        "group_id": group.id,
        "applications_paused": bool(paused),
        "message": "已暂停接收新的加入申请，存量申请仍可处理。" if paused else "已恢复接收加入申请。",
    }


def leave_group(db: Session, *, ctx, group: ForumGroup, member: ForumGroupMember) -> dict[str, Any]:
    """退出小组。

    负责人不能直接退出（请先移交负责人或归档小组）；
    其他管理者退出前必须确保小组仍留有有效管理者，避免小组无人审批。
    """
    is_owner = member.role == "owner" or (
        group.creator_id and group.creator_id == ctx.user_id
    )
    if is_owner:
        raise GroupActionError(
            "你是小组负责人，不能直接退出。请先把负责人移交给其他成员，或归档小组后再退出。",
            409,
        )

    manages = (
        member.role == "co_manager"
        or group.id in (ctx.capability_scope("group_owner").get("group_ids") or [])
    )
    if manages:
        others = active_manager_ids(db, group) - {ctx.user_id}
        if not others:
            pending = pending_request_count(db, group.id)
            if pending:
                raise GroupActionError(
                    f"小组还有 {pending} 条待处理申请，请先处理完毕或把负责人移交给其他成员后再退出。",
                    409,
                )
            raise GroupActionError(
                "退出后该小组将没有管理者，请先移交负责人，或暂停接收申请后再退出。",
                409,
            )

    db.delete(member)
    group.member_count = max(0, (group.member_count or 0) - 1)
    group.updated_at = datetime.now()
    build_audit_event(
        db,
        actor_type="user",
        actor_id=ctx.user_id,
        action="forum.group_leave",
        target_type="forum_group",
        target_id=group.id,
        reason="退出小组",
        result=f"{group.name}（成员数 {group.member_count}）",
    )
    try:
        db.commit()
    except Exception:
        db.rollback()
        raise
    return {
        "group_id": group.id,
        "member_count": group.member_count,
        "message": f"已退出「{group.name}」。",
    }
