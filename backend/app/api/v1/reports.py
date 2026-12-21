"""用户举报入口与个人举报进度。"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.api.deps import DbSession, RequiredUser
from app.models.moderation import Report
from app.models.resources import ForumGroup, ForumGroupMember, ForumPost, Resource
from app.services.permission_service import can_view_resource
from app.services.audit_service import record_audit

router = APIRouter(prefix="/api/reports", tags=["reports"])

REPORT_TARGETS = {
    "resource": Resource,
    "forum_post": ForumPost,
}


class ReportCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    target_type: str = Field(min_length=1, max_length=32)
    target_id: str = Field(default="", max_length=64)
    target_reference: str = Field(default="", max_length=255)
    reason: str = Field(min_length=5, max_length=4000)


def _forum_post_visible(db: DbSession, ctx, post: ForumPost) -> bool:
    if post.status != "published":
        return False
    if not post.group_id:
        return True
    group = db.get(ForumGroup, post.group_id)
    if group is None or group.status != "active":
        return False
    if group.visibility == "public":
        return True
    if not ctx.is_authenticated:
        return False
    if group.visibility == "campus":
        return True
    return (
        db.execute(
            select(ForumGroupMember.id).where(
                ForumGroupMember.group_id == group.id,
                ForumGroupMember.user_id == ctx.user_id,
            )
        ).scalar_one_or_none()
        is not None
    )


@router.post("", status_code=201)
def create_report(
    payload: ReportCreate,
    ctx: RequiredUser,
    db: DbSession,
) -> dict[str, Any]:
    """提交对现存平台内容的举报。"""
    target_model = REPORT_TARGETS.get(payload.target_type)
    if target_model is None:
        raise HTTPException(status_code=422, detail="当前只支持举报资源或论坛帖子。")

    reference = (payload.target_id or payload.target_reference).strip()
    if not reference:
        raise HTTPException(status_code=422, detail="请填写被举报内容的 ID 或完整标题。")

    target = db.get(target_model, reference)
    if target is None and payload.target_reference:
        candidates = db.execute(
            select(target_model)
            .where(target_model.title == reference)
        ).scalars().all()
        if payload.target_type == "resource":
            candidates = [candidate for candidate in candidates if can_view_resource(ctx, candidate)]
        else:
            candidates = [
                candidate for candidate in candidates
                if _forum_post_visible(db, ctx, candidate)
            ]
        if len(candidates) > 1:
            raise HTTPException(
                status_code=409,
                detail="存在多个同名条目，请改用内容 ID 提交举报。",
            )
        target = candidates[0] if candidates else None
    # 只锁定唯一匹配的目标，不对未建索引的标题做全表锁定读。
    if target is not None:
        target = db.get(target_model, target.id, with_for_update=True, populate_existing=True)
    if target is None:
        raise HTTPException(status_code=404, detail="被举报的内容不存在。")
    if payload.target_type == "resource" and not can_view_resource(ctx, target):
        raise HTTPException(status_code=404, detail="被举报的内容不存在。")
    if payload.target_type == "forum_post" and not _forum_post_visible(db, ctx, target):
        raise HTTPException(status_code=404, detail="被举报的内容不存在。")

    target_id = target.id
    # 身份查询已建立 MySQL 一致性快照；等待目标行锁后必须用当前读才能看到刚提交的举报。
    duplicate = db.execute(
        select(Report.id).where(
            Report.reporter_id == ctx.user_id,
            Report.target_type == payload.target_type,
            Report.target_id == target_id,
            Report.status.in_(("submitted", "reviewing")),
        ).limit(1).with_for_update()
    ).scalar_one_or_none()
    if duplicate:
        raise HTTPException(status_code=409, detail="你已提交过该内容的举报，案件仍在处理中。")

    report = Report(
        id=f"rp_{uuid.uuid4().hex[:12]}",
        reporter_id=ctx.user_id,
        target_type=payload.target_type,
        target_id=target_id,
        reason=payload.reason.strip(),
        status="submitted",
        created_at=datetime.now(),
    )
    db.add(report)
    db.flush()
    record_audit(
        db,
        actor_type="user",
        actor_id=ctx.user_id,
        action="report.submit",
        target_type=payload.target_type,
        target_id=target_id,
        reason=payload.reason.strip()[:200],
        result="举报已提交，等待管理员核实",
        case_no=report.id,
    )
    return {
        "report_id": report.id,
        "status": report.status,
        "created_at": report.created_at.isoformat(),
        "message": "举报已提交，管理员会核实处理。",
    }


@router.get("/mine")
def list_my_reports(ctx: RequiredUser, db: DbSession) -> dict[str, Any]:
    rows = db.execute(
        select(Report)
        .where(Report.reporter_id == ctx.user_id)
        .order_by(Report.created_at.desc())
        .limit(100)
    ).scalars().all()
    return {
        "total": len(rows),
        "items": [
            {
                "report_id": row.id,
                "target_type": row.target_type,
                "target_id": row.target_id,
                "reason": row.reason,
                "status": row.status,
                "resolution_note": row.resolution_note or "",
                "created_at": row.created_at.isoformat() if row.created_at else None,
                "reviewed_at": row.reviewed_at.isoformat() if row.reviewed_at else None,
            }
            for row in rows
        ],
    }
