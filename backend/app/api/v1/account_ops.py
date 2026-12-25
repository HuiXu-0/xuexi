"""账号相关接口（V1.0 M16）：教师资格确认、隐私设置、管理端审批。

- 用户侧（`/api/account`）：提交教师资格确认、查看自己的申请、读写隐私设置
- 管理端（`/api/admin`）：处理密码重置申请（发一次性码 / 拒绝）、
  处理教师资格确认（批准即授予 teacher 角色 / 拒绝）

设计约束：
- 教师资格确认通过后**才**授予 `teacher` 基础角色（D1：注册一律 student）
- 管理端每个动作都要写审计（高影响动作）
- 结果通过站内通知送达本人（复用 M16 的通知系统）
"""

from __future__ import annotations

import secrets
import uuid
from datetime import datetime, timedelta
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import DbSession, RequiredUser
from app.models.account_ops import (
    PasswordResetRequest,
    TeacherConfirmation,
    UserPrivacySetting,
)
from app.models.users import Role, User, UserRole
from app.services import registration_service as reg
from app.services.audit_service import record_audit
from app.services.auth_service import hash_password
from app.services.notification_service import notify

router = APIRouter(prefix="/api/account", tags=["account"])
admin_router = APIRouter(prefix="/api/admin", tags=["admin"])

RESET_CODE_TTL_MINUTES = 30


def _require_admin(ctx) -> None:
    if not ctx.is_admin:
        raise HTTPException(status_code=403, detail="仅平台管理员可访问管理端数据。")


def _has_role(db: Session, user_id: str, role_code: str) -> bool:
    row = db.execute(
        select(UserRole)
        .join(Role, Role.id == UserRole.role_id)
        .where(UserRole.user_id == user_id, Role.code == role_code)
    ).first()
    return row is not None


# ══════════════════════════════════════════════════════════════
# 教师资格确认（用户侧）
# ══════════════════════════════════════════════════════════════
class TeacherConfirmBody(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    teacher_no: str = Field(min_length=1, max_length=64, description="工号 / 教工编号")
    department: str = Field(default="", max_length=128, description="院系 / 部门")
    note: str = Field(default="", max_length=1000, description="补充说明")


@router.post("/teacher-confirmation", status_code=201)
def submit_teacher_confirmation(
    payload: TeacherConfirmBody, ctx: RequiredUser, db: DbSession
) -> dict[str, Any]:
    """提交教师资格确认申请。

    通过后由管理员授予 teacher 角色；通过前保持 student 身份。
    """
    if _has_role(db, ctx.user_id, "teacher"):
        raise HTTPException(status_code=409, detail="该账号已是教师身份，无需再次确认。")

    pending = db.execute(
        select(TeacherConfirmation).where(
            TeacherConfirmation.user_id == ctx.user_id,
            TeacherConfirmation.status == "pending",
        )
    ).scalars().first()
    if pending is not None:
        raise HTTPException(status_code=409, detail="已有一条待审核的教师资格确认申请，请等待处理。")

    row = TeacherConfirmation(
        id=f"tc_{uuid.uuid4().hex[:12]}",
        user_id=ctx.user_id,
        status="pending",
        teacher_no=payload.teacher_no,
        department=payload.department,
        note=payload.note,
        created_at=datetime.now(),
    )
    db.add(row)
    db.commit()
    return {
        "id": row.id,
        "status": row.status,
        "message": "教师资格确认申请已提交，等待管理员核验。",
    }


@router.get("/teacher-confirmation/mine")
def my_teacher_confirmation(ctx: RequiredUser, db: DbSession) -> dict[str, Any]:
    """我最近一次的教师资格确认申请（没有就是 null）。"""
    row = db.execute(
        select(TeacherConfirmation)
        .where(TeacherConfirmation.user_id == ctx.user_id)
        .order_by(TeacherConfirmation.created_at.desc())
        .limit(1)
    ).scalars().first()
    if row is None:
        return {"item": None, "is_teacher": _has_role(db, ctx.user_id, "teacher")}
    return {
        "item": {
            "id": row.id,
            "status": row.status,
            "teacher_no": row.teacher_no,
            "department": row.department,
            "review_note": row.review_note,
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "reviewed_at": row.reviewed_at.isoformat() if row.reviewed_at else None,
        },
        "is_teacher": _has_role(db, ctx.user_id, "teacher"),
    }


# ══════════════════════════════════════════════════════════════
# 隐私设置（用户侧）
# ══════════════════════════════════════════════════════════════
class PrivacyBody(BaseModel):
    allow_teacher_remind: bool = True
    show_in_member_list: bool = True
    allow_case_recommend: bool = True


def _privacy_view(row: UserPrivacySetting | None) -> dict[str, Any]:
    return {
        "allow_teacher_remind": True if row is None else bool(row.allow_teacher_remind),
        "show_in_member_list": True if row is None else bool(row.show_in_member_list),
        "allow_case_recommend": True if row is None else bool(row.allow_case_recommend),
    }


@router.get("/privacy")
def get_privacy(ctx: RequiredUser, db: DbSession) -> dict[str, Any]:
    """我的隐私设置（没有保存过 → 默认全开）。"""
    return _privacy_view(db.get(UserPrivacySetting, ctx.user_id))


@router.put("/privacy")
def put_privacy(payload: PrivacyBody, ctx: RequiredUser, db: DbSession) -> dict[str, Any]:
    """保存隐私设置。"""
    row = db.get(UserPrivacySetting, ctx.user_id)
    if row is None:
        row = UserPrivacySetting(user_id=ctx.user_id)
        db.add(row)
    row.allow_teacher_remind = payload.allow_teacher_remind
    row.show_in_member_list = payload.show_in_member_list
    row.allow_case_recommend = payload.allow_case_recommend
    row.updated_at = datetime.now()
    db.commit()
    return _privacy_view(row)


# ══════════════════════════════════════════════════════════════
# 管理端：密码重置申请
# ══════════════════════════════════════════════════════════════
@admin_router.get("/password-reset-requests")
def list_password_reset_requests(
    ctx: RequiredUser,
    db: DbSession,
    status: str | None = None,
    limit: int = Query(50, ge=1, le=200),
) -> dict[str, Any]:
    _require_admin(ctx)
    query = select(PasswordResetRequest).order_by(PasswordResetRequest.requested_at.desc())
    if status:
        query = query.where(PasswordResetRequest.status == status)
    rows = db.execute(query.limit(limit)).scalars().all()

    user_ids = {r.user_id for r in rows}
    users = {
        u.id: u
        for u in db.execute(select(User).where(User.id.in_(user_ids))).scalars().all()
    } if user_ids else {}

    return {
        "total": len(rows),
        "items": [
            {
                "id": r.id,
                "user_id": r.user_id,
                "display_name": users[r.user_id].display_name if r.user_id in users else "",
                "email": users[r.user_id].email if r.user_id in users else "",
                "status": r.status,
                "note": r.note,
                "requested_at": r.requested_at.isoformat() if r.requested_at else None,
                "reviewed_at": r.reviewed_at.isoformat() if r.reviewed_at else None,
                "used_at": r.used_at.isoformat() if r.used_at else None,
                "code_expires_at": r.code_expires_at.isoformat() if r.code_expires_at else None,
            }
            for r in rows
        ],
    }


@admin_router.post("/password-reset-requests/{request_id}/approve")
def approve_password_reset(
    request_id: str, ctx: RequiredUser, db: DbSession
) -> dict[str, Any]:
    """批准重置申请 → 生成一次性重置码（明文只在这里返回一次）。"""
    _require_admin(ctx)
    req = db.execute(
        select(PasswordResetRequest)
        .where(PasswordResetRequest.id == request_id)
        .with_for_update()
    ).scalar_one_or_none()
    if req is None:
        raise HTTPException(status_code=404, detail="重置申请不存在")
    if req.status != "pending":
        raise HTTPException(status_code=409, detail=f"该申请已处理（当前状态 {req.status}）")

    code = f"{secrets.randbelow(10**8):08d}"
    expires = datetime.now() + timedelta(minutes=RESET_CODE_TTL_MINUTES)
    req.status = "approved"
    req.code_hash = hash_password(code)
    req.code_expires_at = expires
    req.reviewed_by = ctx.user_id
    req.reviewed_at = datetime.now()
    record_audit(
        db,
        actor_type="user",
        actor_id=ctx.user_id,
        action="auth.password_reset_approve",
        target_type="user",
        target_id=req.user_id,
        reason="核验身份后批准密码重置申请",
        result=f"已生成一次性重置码（{RESET_CODE_TTL_MINUTES} 分钟有效）",
        case_no=req.id,
    )
    return {
        "request_id": req.id,
        "code": code,
        "expires_at": expires.isoformat(),
        "message": "重置码只显示这一次，请线下交给本人，切勿在公开渠道发送。",
    }


class RejectBody(BaseModel):
    reason: str = Field(default="", max_length=1000)


@admin_router.post("/password-reset-requests/{request_id}/reject")
def reject_password_reset(
    request_id: str, payload: RejectBody, ctx: RequiredUser, db: DbSession
) -> dict[str, Any]:
    _require_admin(ctx)
    req = db.execute(
        select(PasswordResetRequest)
        .where(PasswordResetRequest.id == request_id)
        .with_for_update()
    ).scalar_one_or_none()
    if req is None:
        raise HTTPException(status_code=404, detail="重置申请不存在")
    if req.status != "pending":
        raise HTTPException(status_code=409, detail=f"该申请已处理（当前状态 {req.status}）")

    req.status = "rejected"
    req.reviewed_by = ctx.user_id
    req.reviewed_at = datetime.now()
    record_audit(
        db,
        actor_type="user",
        actor_id=ctx.user_id,
        action="auth.password_reset_reject",
        target_type="user",
        target_id=req.user_id,
        reason=payload.reason or "核验未通过，拒绝密码重置申请",
        result="已拒绝",
        case_no=req.id,
    )
    return {"request_id": req.id, "status": req.status}


# ══════════════════════════════════════════════════════════════
# 管理端：教师资格确认
# ══════════════════════════════════════════════════════════════
@admin_router.get("/teacher-confirmations")
def list_teacher_confirmations(
    ctx: RequiredUser,
    db: DbSession,
    status: str | None = None,
    limit: int = Query(50, ge=1, le=200),
) -> dict[str, Any]:
    _require_admin(ctx)
    query = select(TeacherConfirmation).order_by(TeacherConfirmation.created_at.desc())
    if status:
        query = query.where(TeacherConfirmation.status == status)
    rows = db.execute(query.limit(limit)).scalars().all()

    user_ids = {r.user_id for r in rows}
    users = {
        u.id: u
        for u in db.execute(select(User).where(User.id.in_(user_ids))).scalars().all()
    } if user_ids else {}

    return {
        "total": len(rows),
        "items": [
            {
                "id": r.id,
                "user_id": r.user_id,
                "display_name": users[r.user_id].display_name if r.user_id in users else "",
                "email": users[r.user_id].email if r.user_id in users else "",
                "status": r.status,
                "teacher_no": r.teacher_no,
                "department": r.department,
                "note": r.note,
                "review_note": r.review_note,
                "created_at": r.created_at.isoformat() if r.created_at else None,
                "reviewed_at": r.reviewed_at.isoformat() if r.reviewed_at else None,
            }
            for r in rows
        ],
    }


@admin_router.post("/teacher-confirmations/{confirm_id}/approve")
def approve_teacher_confirmation(
    confirm_id: str, ctx: RequiredUser, db: DbSession
) -> dict[str, Any]:
    """批准教师资格确认 → 授予 teacher 基础角色 + 通知本人。"""
    _require_admin(ctx)
    row = db.execute(
        select(TeacherConfirmation)
        .where(TeacherConfirmation.id == confirm_id)
        .with_for_update()
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="教师资格确认申请不存在")
    if row.status != "pending":
        raise HTTPException(status_code=409, detail=f"该申请已处理（当前状态 {row.status}）")

    user = db.get(User, row.user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="账号不存在")

    reg.grant_base_role(db, user_id=row.user_id, role_code="teacher", granted_by=ctx.user_id)
    row.status = "approved"
    row.reviewed_by = ctx.user_id
    row.reviewed_at = datetime.now()

    notify(
        db,
        user_id=row.user_id,
        kind="teacher_confirmation",
        title="教师资格确认已通过",
        body="你的教师身份已确认，重新登录后可使用教师端功能。",
        link="/profile",
        ref_type="teacher_confirmation",
        ref_id=row.id,
        dedupe_key=f"teacher_confirmation:{row.id}",
    )
    record_audit(
        db,
        actor_type="user",
        actor_id=ctx.user_id,
        action="account.teacher_confirm_approve",
        target_type="user",
        target_id=row.user_id,
        reason="核验教师资格并授予教师角色",
        result=f"{user.display_name} → teacher",
        case_no=row.id,
    )
    return {"id": row.id, "status": row.status, "role_granted": "teacher"}


@admin_router.post("/teacher-confirmations/{confirm_id}/reject")
def reject_teacher_confirmation(
    confirm_id: str, payload: RejectBody, ctx: RequiredUser, db: DbSession
) -> dict[str, Any]:
    _require_admin(ctx)
    row = db.execute(
        select(TeacherConfirmation)
        .where(TeacherConfirmation.id == confirm_id)
        .with_for_update()
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="教师资格确认申请不存在")
    if row.status != "pending":
        raise HTTPException(status_code=409, detail=f"该申请已处理（当前状态 {row.status}）")

    row.status = "rejected"
    row.review_note = payload.reason
    row.reviewed_by = ctx.user_id
    row.reviewed_at = datetime.now()

    notify(
        db,
        user_id=row.user_id,
        kind="teacher_confirmation",
        title="教师资格确认未通过",
        body=payload.reason or "本次教师资格确认未通过。",
        link="/profile",
        ref_type="teacher_confirmation",
        ref_id=row.id,
        dedupe_key=f"teacher_confirmation:{row.id}",
    )
    record_audit(
        db,
        actor_type="user",
        actor_id=ctx.user_id,
        action="account.teacher_confirm_reject",
        target_type="user",
        target_id=row.user_id,
        reason=payload.reason or "教师资格确认未通过",
        result="已拒绝",
        case_no=row.id,
    )
    return {"id": row.id, "status": row.status}
