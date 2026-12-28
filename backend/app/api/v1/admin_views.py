"""管理端读接口。

## 为什么单独一个模块

管理端 9 个页面里，此前只有 3 个接了后端（账号、审计、模型服务），
其余 6 个（概览 / 举报 / 通知 / 反馈 / 规则 / Agent）**读的是前端静态数据** ——
数据库里明明有对应的表与内容，界面却显示着写死的假数据。

这些接口把真实数据接出来，形状与前端页面需要的展示字段对齐。

## 权限

全部要求 `ctx.is_admin` —— 管理端不对外开放（设计书 §4 的三端分权）。
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.api.deps import DbSession, RequiredUser
from app.api.v1.feedback import feedback_kind
from app.models.agent_ops import AgentConfig, AgentFeedback, AgentRun
from app.models.audit import AuditEvent
from app.models.llm_providers import LlmProvider
from app.models.moderation import (
    Appeal,
    ModerationCase,
    ModerationRule,
    ModerationRuleVersion,
    Report,
)
from app.models.resources import Category, Resource, ResourceOfficialNotice, ResourceTag, Tag
from app.models.users import User
from app.services import prompt_service
from app.services.audit_service import record_audit
from app.services.moderation_rules import create_rule_version
from app.services.notification_service import notify

router = APIRouter(prefix="/api/admin", tags=["admin"])


def _require_admin(ctx) -> None:
    if not ctx.is_admin:
        raise HTTPException(status_code=403, detail="仅平台管理员可访问管理端数据。")


def _loads(raw: str | None, fallback: Any) -> Any:
    """把库里的 JSON 文本读成结构，失败就用兜底值。"""
    if not raw:
        return fallback
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return fallback


# ═════════════════════════════════════════════════════════════
# 概览
# ═════════════════════════════════════════════════════════════
@router.get("/overview")
def overview(ctx: RequiredUser, db: DbSession) -> dict[str, Any]:
    """管理端首页的概览统计。

    数字全部从库里现算 —— 写死在前端的统计卡片会与真实数据长期背离。
    """
    _require_admin(ctx)

    def count(model, *conditions) -> int:
        q = select(func.count()).select_from(model)
        for c in conditions:
            q = q.where(c)
        return db.execute(q).scalar_one()

    resource_by_status = {}
    for status, n in db.execute(
        select(Resource.status, func.count()).group_by(Resource.status)
    ).all():
        resource_by_status[status] = n

    resource_by_type = {}
    for rtype, n in db.execute(
        select(Resource.resource_type, func.count()).group_by(Resource.resource_type)
    ).all():
        resource_by_type[rtype] = n

    case_by_status = {}
    for status, n in db.execute(
        select(ModerationCase.status, func.count()).group_by(ModerationCase.status)
    ).all():
        case_by_status[status] = n

    runs_total = db.execute(select(func.count()).select_from(AgentRun)).scalar_one()

    return {
        "users": {
            "total": count(User),
            "active": count(User, User.status == "active"),
            "disabled": count(User, User.status == "disabled"),
            "restricted": count(User, User.restriction.is_not(None)),
        },
        "resources": {
            "total": count(Resource),
            "by_status": resource_by_status,
            "by_type": resource_by_type,
            "published": resource_by_status.get("published", 0),
            "draft": resource_by_status.get("draft", 0),
        },
        "moderation": {
            "cases_total": count(ModerationCase),
            "cases_by_status": case_by_status,
            "pending": case_by_status.get("pending_human_review", 0)
            + case_by_status.get("created", 0),
            "open_reports": count(Report, Report.status.in_(("submitted", "reviewing"))),
            "open_appeals": count(Appeal, Appeal.status == "submitted"),
            "open_feedback": count(AgentFeedback, AgentFeedback.status.in_(("new", "triaged"))),
        },
        "agent": {
            "runs_total": runs_total,
            "feedback_total": count(AgentFeedback),
        },
        "audit": {
            "events_total": count(AuditEvent),
        },
        "generated_at": datetime.now().isoformat(),
    }


# ═════════════════════════════════════════════════════════════
# 官方通知
# ═════════════════════════════════════════════════════════════
@router.get("/notices")
def list_notices(
    ctx: RequiredUser,
    db: DbSession,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> dict[str, Any]:
    """官方通知列表（resource_official_notices 扩展表）。"""
    _require_admin(ctx)
    rows = db.execute(
        select(Resource, ResourceOfficialNotice)
        .join(ResourceOfficialNotice, ResourceOfficialNotice.resource_id == Resource.id)
        .order_by(Resource.updated_at.desc())
        .limit(limit)
        .offset(offset)
    ).all()

    items = []
    for res, notice in rows:
        items.append(
            {
                "notice_id": res.id,
                "version": res.version,
                "visibility": res.visibility,
                "title": res.title,
                "summary": res.summary or "",
                "body": notice.body or "",
                "publisher_org": notice.publisher_org,
                "effective_at": notice.effective_at.isoformat() if notice.effective_at else None,
                "expires_at": notice.expires_at.isoformat() if notice.expires_at else None,
                "importance": notice.importance,
                "pinned": bool(notice.pinned),
                "status": res.status,
                "updated_at": res.updated_at.isoformat() if res.updated_at else None,
            }
        )
    return {"total": len(items), "items": items, "limit": limit, "offset": offset}


# ═════════════════════════════════════════════════════════════
# 用户反馈
# ═════════════════════════════════════════════════════════════
@router.get("/feedback")
def list_feedback(
    ctx: RequiredUser,
    db: DbSession,
    status: str | None = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> dict[str, Any]:
    """用户反馈列表（agent_feedback）。"""
    _require_admin(ctx)
    q = select(AgentFeedback).order_by(AgentFeedback.created_at.desc())
    if status:
        q = q.where(AgentFeedback.status == status)
    rows = db.execute(q.limit(limit).offset(offset)).scalars().all()

    items = [
        {
            "feedback_id": f.id,
            "kind": feedback_kind(f),
            "agent_name": f.agent_name,
            "target_type": f.target_type,
            "target_id": f.target_id,
            "feedback_type": f.feedback_type,
            "reason_code": f.reason_code,
            "reason_text": f.reason_text or "",
            "matched_rule_id": f.matched_rule_id,
            "rule_version": f.rule_version,
            "severity": f.severity,
            "status": f.status,
            "triaged_by": f.triaged_by,
            "triaged_at": f.triaged_at.isoformat() if f.triaged_at else None,
            "resolution_note": f.resolution_note or "",
            "user_id": f.user_id,
            "created_at": f.created_at.isoformat() if f.created_at else None,
        }
        for f in rows
    ]
    return {"total": len(items), "items": items, "limit": limit, "offset": offset}


class FeedbackTriageRequest(BaseModel):
    """管理员更新反馈分诊状态。"""

    status: str = Field(min_length=1, max_length=32)
    resolution_note: str = Field(default="", max_length=4000)


@router.patch("/feedback/{feedback_id}")
def triage_feedback(
    feedback_id: str,
    payload: FeedbackTriageRequest,
    ctx: RequiredUser,
    db: DbSession,
) -> dict[str, Any]:
    """持久化反馈分诊状态与处理结论。"""
    _require_admin(ctx)
    if payload.status not in {"triaged", "resolved", "rejected"}:
        raise HTTPException(
            status_code=422,
            detail="反馈状态只能更新为 triaged / resolved / rejected",
        )

    feedback = db.execute(
        select(AgentFeedback)
        .where(AgentFeedback.id == feedback_id)
        .with_for_update()
    ).scalar_one_or_none()
    if feedback is None:
        raise HTTPException(status_code=404, detail="反馈不存在")

    allowed_next = {
        "new": {"triaged", "rejected"},
        "triaged": {"resolved", "rejected"},
    }
    if payload.status not in allowed_next.get(feedback.status, set()):
        raise HTTPException(
            status_code=409,
            detail=f"反馈不能从「{feedback.status}」变更为「{payload.status}」。",
        )

    note = payload.resolution_note.strip()
    if payload.status in {"resolved", "rejected"} and not note:
        raise HTTPException(
            status_code=422,
            detail="处理完成或驳回反馈时必须填写处理说明。",
        )

    feedback.status = payload.status
    feedback.triaged_by = ctx.user_id
    feedback.triaged_at = datetime.now()
    feedback.resolution_note = note or feedback.resolution_note
    record_audit(
        db,
        actor_type="user",
        actor_id=ctx.user_id,
        action=f"feedback.{payload.status}",
        target_type="agent_feedback",
        target_id=feedback.id,
        reason=note or f"反馈状态变更为 {payload.status}",
        result=f"反馈状态已更新为 {payload.status}",
        case_no=feedback.id,
    )
    return {
        "feedback_id": feedback.id,
        "status": feedback.status,
        "triaged_by": feedback.triaged_by,
        "triaged_at": feedback.triaged_at.isoformat() if feedback.triaged_at else None,
        "resolution_note": feedback.resolution_note or "",
    }


# ═════════════════════════════════════════════════════════════
# 举报与申诉
# ═════════════════════════════════════════════════════════════
@router.get("/reports")
def list_reports(
    ctx: RequiredUser,
    db: DbSession,
    status: str | None = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> dict[str, Any]:
    """举报列表（reports + appeals）。"""
    _require_admin(ctx)
    q = select(Report).order_by(Report.created_at.desc())
    if status:
        q = q.where(Report.status == status)
    rows = db.execute(q.limit(limit).offset(offset)).scalars().all()

    # 举报与申诉是不同流程；只附同一类内容最近的申诉，不按裸 ID 跨表匹配。
    related = {}
    if rows:
        for content_type, content_id, appeal in db.execute(
            select(ModerationCase.content_type, ModerationCase.content_id, Appeal)
            .join(Appeal, Appeal.case_id == ModerationCase.id)
            .where(ModerationCase.content_id.in_({r.target_id for r in rows}))
            .order_by(Appeal.created_at.desc(), Appeal.id.desc())
        ):
            related.setdefault((content_type, content_id), appeal)
            if content_type in {
                "platform_note", "external_resource", "project_case", "competition", "official_notice"
            }:
                related.setdefault(("resource", content_id), appeal)

    items = []
    for r in rows:
        appeal = related.get((r.target_type, r.target_id))
        items.append(
            {
                "report_id": r.id,
                "reporter_id": r.reporter_id,
                "target_type": r.target_type,
                "target_id": r.target_id,
                "reason": r.reason,
                "status": r.status,
                "resolution_note": r.resolution_note or "",
                "reviewed_by": r.reviewed_by,
                "reviewed_at": r.reviewed_at.isoformat() if r.reviewed_at else None,
                "created_at": r.created_at.isoformat() if r.created_at else None,
                "appeal": (
                    {
                        "appeal_id": appeal.id,
                        "reason": appeal.reason,
                        "status": appeal.status,
                        "created_at": appeal.created_at.isoformat() if appeal.created_at else None,
                    }
                    if appeal is not None
                    else None
                ),
            }
        )
    return {"total": len(items), "items": items, "limit": limit, "offset": offset}


class ReportReviewRequest(BaseModel):
    status: str = Field(min_length=1, max_length=32)
    resolution_note: str = Field(default="", max_length=4000)


@router.patch("/reports/{report_id}")
def review_report(
    report_id: str,
    payload: ReportReviewRequest,
    ctx: RequiredUser,
    db: DbSession,
) -> dict[str, Any]:
    _require_admin(ctx)
    report = db.execute(
        select(Report).where(Report.id == report_id).with_for_update()
    ).scalar_one_or_none()
    if report is None:
        raise HTTPException(status_code=404, detail="举报不存在")

    allowed_next = {
        "submitted": {"reviewing", "dismissed"},
        "reviewing": {"resolved", "dismissed"},
        "resolved": {"closed"},
        "dismissed": {"closed"},
    }
    if payload.status not in allowed_next.get(report.status, set()):
        raise HTTPException(
            status_code=409,
            detail=f"举报不能从「{report.status}」变更为「{payload.status}」。",
        )
    note = payload.resolution_note.strip()
    if payload.status in {"resolved", "dismissed"} and not note:
        raise HTTPException(status_code=422, detail="处理举报或判定不成立时必须填写理由。")

    report.status = payload.status
    report.reviewed_by = ctx.user_id
    report.reviewed_at = datetime.now()
    # 结案说明只进入审计，不能把提交者可见的核实结论替换成归档备注。
    if payload.status != "closed":
        report.resolution_note = note or report.resolution_note

    # 举报处置结果送达举报人（设计书 §10.5）。
    # 只在有结论（成立/不成立）时发 —— reviewing 是中间态，不算「结果」。
    if payload.status in {"resolved", "dismissed"}:
        notify(
            db,
            user_id=report.reporter_id,
            kind="report_result",
            title="你的举报已处理" if payload.status == "resolved" else "你的举报经核实不成立",
            body=note or report.resolution_note or "",
            link="/profile",
            ref_type="report",
            ref_id=report.id,
            dedupe_key=f"report:{report.id}:{payload.status}",
        )

    record_audit(
        db,
        actor_type="user",
        actor_id=ctx.user_id,
        action=f"report.{payload.status}",
        target_type=report.target_type,
        target_id=report.target_id,
        reason=note or f"举报状态变更为 {payload.status}",
        result=f"举报状态已更新为 {payload.status}",
        case_no=report.id,
    )
    return {
        "report_id": report.id,
        "status": report.status,
        "reviewed_by": report.reviewed_by,
        "reviewed_at": report.reviewed_at.isoformat() if report.reviewed_at else None,
        "resolution_note": report.resolution_note or "",
    }


@router.get("/appeals")
def list_appeals(
    ctx: RequiredUser,
    db: DbSession,
    status: str | None = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> dict[str, Any]:
    _require_admin(ctx)
    query = select(Appeal).order_by(Appeal.created_at.desc())
    if status:
        query = query.where(Appeal.status == status)
    rows = db.execute(query.limit(limit).offset(offset)).scalars().all()
    return {
        "total": len(rows),
        "items": [
            {
                "appeal_id": row.id,
                "case_id": row.case_id,
                "appellant_id": row.appellant_id,
                "reason": row.reason,
                "status": row.status,
                "resolution_note": row.resolution_note or "",
                "reviewed_at": row.reviewed_at.isoformat() if row.reviewed_at else None,
                "created_at": row.created_at.isoformat() if row.created_at else None,
            }
            for row in rows
        ],
        "limit": limit,
        "offset": offset,
    }


@router.patch("/appeals/{appeal_id}")
def review_appeal(
    appeal_id: str,
    payload: ReportReviewRequest,
    ctx: RequiredUser,
    db: DbSession,
) -> dict[str, Any]:
    _require_admin(ctx)
    if payload.status not in {"appeal_accepted", "appeal_rejected"}:
        raise HTTPException(
            status_code=422,
            detail="申诉结论只能是 appeal_accepted / appeal_rejected",
        )
    appeal = db.execute(
        select(Appeal).where(Appeal.id == appeal_id).with_for_update()
    ).scalar_one_or_none()
    if appeal is None:
        raise HTTPException(status_code=404, detail="申诉不存在")
    if appeal.status != "submitted":
        raise HTTPException(status_code=409, detail="该申诉已经处理，不能重复处置")
    note = payload.resolution_note.strip()
    if not note:
        raise HTTPException(status_code=422, detail="申诉结论必须填写处理理由。")

    case = db.execute(
        select(ModerationCase)
        .where(ModerationCase.id == appeal.case_id)
        .with_for_update()
    ).scalar_one_or_none()
    if case is None:
        raise HTTPException(status_code=409, detail="申诉对应的审核案件不存在")
    if case.status != "appealed":
        raise HTTPException(status_code=409, detail="审核案件状态已改变，请刷新后再处理。")
    appeal.status = payload.status
    appeal.reviewed_by = ctx.user_id
    appeal.reviewed_at = datetime.now()
    appeal.resolution_note = note
    case.status = (
        "pending_human_review"
        if payload.status == "appeal_accepted"
        else "appeal_rejected"
    )

    # 申诉结论送达申诉人（设计书 §10.5）。
    notify(
        db,
        user_id=appeal.appellant_id,
        kind="appeal_result",
        title="申诉已受理，案件将重新审核"
        if payload.status == "appeal_accepted"
        else "申诉未通过",
        body=note,
        link="/profile",
        ref_type="appeal",
        ref_id=appeal.id,
        dedupe_key=f"appeal:{appeal.id}",
    )

    record_audit(
        db,
        actor_type="user",
        actor_id=ctx.user_id,
        action=f"moderation.{payload.status}",
        target_type=case.content_type,
        target_id=case.content_id,
        reason=note,
        result=f"申诉已处理：{payload.status}",
        case_no=case.id,
    )
    return {
        "appeal_id": appeal.id,
        "case_id": appeal.case_id,
        "status": appeal.status,
        "resolution_note": appeal.resolution_note,
    }


# ═════════════════════════════════════════════════════════════
# 审核规则
# ═════════════════════════════════════════════════════════════
@router.get("/rules")
def list_rules(ctx: RequiredUser, db: DbSession) -> dict[str, Any]:
    """审核规则列表（含当前版本号）。"""
    _require_admin(ctx)
    rows = db.execute(select(ModerationRule).order_by(ModerationRule.id)).scalars().all()

    versions = {}
    for v in db.execute(select(ModerationRuleVersion)).scalars().all():
        versions.setdefault(v.rule_id, []).append(v)

    items = []
    for r in rows:
        vs = sorted(versions.get(r.id, []), key=lambda x: x.version, reverse=True)
        current = vs[0] if vs else None
        items.append(
            {
                "rule_id": r.id,
                "name": r.name,
                "rule_type": r.rule_type,
                "scope": r.scope,
                "severity": r.severity,
                "enabled": bool(r.enabled),
                "body": r.body,
                "version": current.version if current else 1,
                "version_count": len(vs),
                "change_reason": current.change_reason if current else "",
                "versions": [
                    {
                        "version": v.version,
                        "body": v.body,
                        "change_reason": v.change_reason,
                        "created_at": v.created_at.isoformat() if v.created_at else None,
                    }
                    for v in vs
                ],
                "updated_at": (current.created_at if current else r.created_at).isoformat()
                if (current.created_at if current else r.created_at)
                else None,
            }
        )
    return {"total": len(items), "items": items}


class RuleUpdate(BaseModel):
    body: str | None = Field(default=None, max_length=20000)
    enabled: bool | None = None
    reason: str = Field(min_length=1, max_length=2000)
    rollback_version: int | None = Field(default=None, ge=1)


@router.patch("/rules/{rule_id}")
def update_rule(rule_id: str, payload: RuleUpdate, ctx: RequiredUser, db: DbSession) -> dict[str, Any]:
    """保存审核规则版本、启停或从历史版本回滚。"""
    _require_admin(ctx)
    rule = db.get(ModerationRule, rule_id, with_for_update=True)
    if rule is None:
        raise HTTPException(status_code=404, detail="审核规则不存在")
    reason = payload.reason.strip()
    if not reason:
        raise HTTPException(status_code=422, detail="请填写规则变更理由")

    if payload.rollback_version is not None:
        target = db.execute(
            select(ModerationRuleVersion).where(
                ModerationRuleVersion.rule_id == rule_id,
                ModerationRuleVersion.version == payload.rollback_version,
            )
        ).scalar_one_or_none()
        if target is None:
            raise HTTPException(status_code=404, detail="目标规则版本不存在")
        body = target.body
        version = create_rule_version(
            db, rule_id=rule_id, body=body, change_reason=f"回滚至 v{payload.rollback_version}：{reason}",
            created_by=ctx.user_id,
        )
        rule.body = body
    elif payload.body is not None:
        version = create_rule_version(
            db, rule_id=rule_id, body=payload.body, change_reason=reason, created_by=ctx.user_id
        )
        rule.body = payload.body
    else:
        version = None

    if payload.enabled is not None:
        rule.enabled = payload.enabled
    db.flush()
    record_audit(
        db, actor_type="user", actor_id=ctx.user_id, action="moderation.rule_update",
        target_type="moderation_rule", target_id=rule_id, reason=reason,
        result=f"enabled={bool(rule.enabled)}; version={version.version if version else 'unchanged'}",
    )
    return {
        "rule_id": rule.id, "body": rule.body, "enabled": bool(rule.enabled),
        "version": version.version if version else None,
    }


# ═════════════════════════════════════════════════════════════
# Agent 运行记录
# ═════════════════════════════════════════════════════════════
@router.get("/agents/runs")
def list_agent_runs(
    ctx: RequiredUser,
    db: DbSession,
    agent_name: str | None = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> dict[str, Any]:
    """Agent 运行记录（agent_runs）。"""
    _require_admin(ctx)
    q = select(AgentRun).order_by(AgentRun.created_at.desc())
    if agent_name:
        q = q.where(AgentRun.agent_name == agent_name)
    rows = db.execute(q.limit(limit).offset(offset)).scalars().all()

    items = [
        {
            "run_id": r.id,
            "agent_name": r.agent_name,
            "agent_version": r.agent_version,
            "prompt_version": r.prompt_version,
            "model_name": r.model_name,
            "request_id": r.request_id,
            "trace_id": r.trace_id,
            "user_id": r.user_id,
            "tools_called": _loads(r.tools_called, []),
            "duration_ms": r.duration_ms,
            "token_usage": r.token_usage,
            "cost": r.cost,
            "final_status": r.final_status,
            "error_code": r.error_code,
            "output_valid": r.output_valid,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]
    return {"total": len(items), "items": items, "limit": limit, "offset": offset}


# ═════════════════════════════════════════════════════════════
# Agent 提示词管理（版本化：保存/回滚/恢复默认都生成新版本）
# ═════════════════════════════════════════════════════════════
class AgentPromptSaveBody(BaseModel):
    content: str = Field(min_length=1, max_length=8000)
    reason: str = Field(min_length=1, max_length=500, description="修改理由，不可为空")


class AgentPromptRollbackBody(BaseModel):
    version: int = Field(ge=1)
    reason: str = Field(min_length=1, max_length=500, description="回滚理由，不可为空")


class AgentPromptResetBody(BaseModel):
    reason: str = Field(min_length=1, max_length=500, description="恢复默认的理由，不可为空")


@router.get("/agent-prompts")
def list_agent_prompts(ctx: RequiredUser, db: DbSession) -> dict[str, Any]:
    """三个 Agent 当前生效的系统提示词与版本信息。"""
    _require_admin(ctx)
    items = prompt_service.list_prompts(db)
    return {"total": len(items), "items": items}


@router.get("/agent-prompts/{agent_key}/versions")
def list_agent_prompt_versions(
    agent_key: str, ctx: RequiredUser, db: DbSession
) -> dict[str, Any]:
    """某个 Agent 的历史提示词版本（含全文，供查看与回滚）。"""
    _require_admin(ctx)
    try:
        items = prompt_service.list_versions(db, agent_key)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"agent_key": agent_key, "total": len(items), "items": items}


@router.post("/agent-prompts/{agent_key}")
def save_agent_prompt(
    agent_key: str,
    payload: AgentPromptSaveBody,
    ctx: RequiredUser,
    db: DbSession,
) -> dict[str, Any]:
    """保存并启用新的提示词版本（旧版本保留，不清空历史）。"""
    _require_admin(ctx)
    try:
        result = prompt_service.save_prompt_version(
            db,
            agent_key=agent_key,
            content=payload.content,
            reason=payload.reason,
            created_by=ctx.user_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    record_audit(
        db,
        actor_type="user",
        actor_id=ctx.user_id,
        action="agent.prompt_update",
        target_type="agent_prompt",
        target_id=agent_key,
        reason=payload.reason.strip(),
        result=f"v{result.get('from_version', 0)} → v{result['version']}",
    )
    return result


@router.post("/agent-prompts/{agent_key}/rollback")
def rollback_agent_prompt(
    agent_key: str,
    payload: AgentPromptRollbackBody,
    ctx: RequiredUser,
    db: DbSession,
) -> dict[str, Any]:
    """回滚到指定历史版本：复制成新版本并启用，不删除历史。"""
    _require_admin(ctx)
    try:
        result = prompt_service.rollback_prompt(
            db,
            agent_key=agent_key,
            target_version=payload.version,
            reason=payload.reason,
            created_by=ctx.user_id,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    record_audit(
        db,
        actor_type="user",
        actor_id=ctx.user_id,
        action="agent.prompt_rollback",
        target_type="agent_prompt",
        target_id=agent_key,
        reason=payload.reason.strip(),
        result=f"v{result.get('from_version', 0)} → v{result['version']}（内容来自 v{payload.version}）",
    )
    return result


@router.post("/agent-prompts/{agent_key}/reset-default")
def reset_agent_prompt(
    agent_key: str,
    payload: AgentPromptResetBody,
    ctx: RequiredUser,
    db: DbSession,
) -> dict[str, Any]:
    """恢复代码内置默认提示词：同样生成一个新版本并启用。"""
    _require_admin(ctx)
    try:
        result = prompt_service.reset_prompt_default(
            db,
            agent_key=agent_key,
            reason=payload.reason,
            created_by=ctx.user_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    record_audit(
        db,
        actor_type="user",
        actor_id=ctx.user_id,
        action="agent.prompt_reset",
        target_type="agent_prompt",
        target_id=agent_key,
        reason=payload.reason.strip(),
        result=f"v{result.get('from_version', 0)} → v{result['version']}（恢复默认）",
    )
    return result


# ═════════════════════════════════════════════════════════════
# 系统配置
# ═════════════════════════════════════════════════════════════
@router.get("/config")
def list_config(ctx: RequiredUser, db: DbSession) -> dict[str, Any]:
    """系统配置概览（模型服务 + 各项开关的真实状态）。"""
    _require_admin(ctx)
    providers = db.execute(select(LlmProvider).order_by(LlmProvider.sort_order)).scalars().all()
    active = db.execute(
        select(LlmProvider).where(
            LlmProvider.is_active.is_(True), LlmProvider.enabled.is_(True)
        )
    ).scalars().first()

    return {
        "llm": {
            "active_provider_id": active.id if active else None,
            "active_provider_name": active.name if active else None,
            "providers": [
                {
                    "id": p.id,
                    "code": p.code,
                    "name": p.name,
                    "protocol": p.protocol,
                    "is_active": bool(p.is_active),
                    "enabled": bool(p.enabled),
                    "is_builtin": bool(p.is_builtin),
                    "sort_order": p.sort_order,
                }
                for p in providers
            ],
        },
        "moderation": {
            "rules_total": db.execute(select(func.count()).select_from(ModerationRule)).scalar_one(),
            "rules_enabled": db.execute(
                select(func.count()).select_from(ModerationRule).where(ModerationRule.enabled.is_(True))
            ).scalar_one(),
            "cases_open": db.execute(
                select(func.count()).select_from(ModerationCase).where(
                    ModerationCase.status.in_(("created", "analyzing", "pending_human_review"))
                )
            ).scalar_one(),
        },
        "content": {
            "resources_total": db.execute(select(func.count()).select_from(Resource)).scalar_one(),
        },
        "taxonomy": {
            "categories": [
                {
                    "id": row.id, "name": row.name, "kind": row.kind,
                    "status": row.status, "note": row.note or "",
                    "usage_count": db.execute(
                        select(func.count()).select_from(Resource).where(Resource.category_id == row.id)
                    ).scalar_one(),
                }
                for row in db.execute(select(Category).order_by(Category.name)).scalars().all()
            ],
            "tags": [
                {
                    "id": row.id, "name": row.name, "kind": row.tag_group,
                    "state": row.status, "canonical_tag_id": row.canonical_tag_id,
                    "usage_count": db.execute(
                        select(func.count()).select_from(ResourceTag).where(ResourceTag.tag_id == row.id)
                    ).scalar_one(),
                }
                for row in db.execute(select(Tag).order_by(Tag.name)).scalars().all()
            ],
        },
        "generated_at": datetime.now().isoformat(),
    }


class TaxonomyUpdate(BaseModel):
    status: str | None = None
    migration: str | None = None
    target_id: str | None = None
    reason: str = Field(min_length=1, max_length=2000)


@router.patch("/taxonomy/{kind}/{entity_id}")
def update_taxonomy(
    kind: str, entity_id: str, payload: TaxonomyUpdate, ctx: RequiredUser, db: DbSession
) -> dict[str, Any]:
    """维护真实资源分类与标签，并明确处理既有引用。"""
    _require_admin(ctx)
    if not get_settings().local_mode:
        raise HTTPException(status_code=403, detail="试点期间暂不开放批量迁移。")
    reason = payload.reason.strip()
    if not reason:
        raise HTTPException(status_code=422, detail="请填写配置变更理由")
    if payload.status not in {None, "active", "disabled"}:
        raise HTTPException(status_code=422, detail="配置状态不合法")

    if kind == "category":
        row = db.get(Category, entity_id)
        if row is None:
            raise HTTPException(status_code=404, detail="资源分类不存在")
        if payload.status == "disabled":
            if payload.migration not in {"merge", "other", "keep"}:
                raise HTTPException(status_code=422, detail="停用分类需要选择既有内容处理方式")
            if payload.migration in {"merge", "other"}:
                target_id = payload.target_id
                if payload.migration == "other" and not target_id:
                    target = db.execute(
                        select(Category).where(Category.name == "其他", Category.status == "active")
                    ).scalars().first()
                    target_id = target.id if target else None
                target = db.get(Category, target_id) if target_id else None
                if target is None or target.id == row.id or target.status != "active":
                    raise HTTPException(status_code=422, detail="请指定有效的启用中目标分类")
                db.query(Resource).filter(Resource.category_id == row.id).update(
                    {Resource.category_id: target.id}, synchronize_session=False
                )
            row.status = "disabled"
        elif payload.status == "active":
            row.status = "active"
        result = {"id": row.id, "name": row.name, "status": row.status}
    elif kind == "tag":
        row = db.get(Tag, entity_id)
        if row is None:
            raise HTTPException(status_code=404, detail="标签不存在")
        if payload.status == "active":
            row.status = "active"
        elif payload.status == "disabled":
            if not payload.target_id:
                raise HTTPException(status_code=422, detail="停用标签前请指定合并目标")
            target = db.get(Tag, payload.target_id)
            if target is None or target.id == row.id or target.status != "active" or target.tag_group != row.tag_group:
                raise HTTPException(status_code=422, detail="合并目标标签不合法")
            links = db.execute(
                select(ResourceTag).where(ResourceTag.tag_id == row.id)
            ).scalars().all()
            for link in links:
                existing = db.get(ResourceTag, (link.resource_id, target.id))
                db.delete(link)
                if existing is None:
                    db.add(ResourceTag(resource_id=link.resource_id, tag_id=target.id))
            row.canonical_tag_id = target.id
            row.status = "disabled"
        result = {"id": row.id, "name": row.name, "status": row.status}
    else:
        raise HTTPException(status_code=404, detail="不支持的配置类型")

    db.flush()
    record_audit(
        db, actor_type="user", actor_id=ctx.user_id, action="admin.taxonomy_update",
        target_type=kind, target_id=entity_id, reason=reason,
        result=json.dumps(result, ensure_ascii=False),
    )
    return result


# ═════════════════════════════════════════════════════════════
# 通用高影响动作 —— 让前端的管理端操作真的落库
# ═════════════════════════════════════════════════════════════
class AdminActionRequest(BaseModel):
    """管理端的高影响动作。

    早前前端的 `applyAdminAction` 只往浏览器内存写一条审计记录 ——
    **刷新就没了**，服务器上没有任何痕迹。
    这条接口让动作真的落进 `audit_events` 表。
    """

    action: str = Field(min_length=1, max_length=64, description="动作类型，如 notice.publish")
    target_type: str = Field(min_length=1, max_length=32, description="对象类型，如 notice")
    target_id: str = Field(default="", max_length=64)
    reason: str = Field(min_length=1, max_length=2000, description="处理理由，不可为空")
    case_no: str = Field(default="", max_length=64)
    result: str = Field(default="", max_length=1000)


@router.post("/actions")
def admin_action(
    payload: AdminActionRequest, ctx: RequiredUser, db: DbSession
) -> dict[str, Any]:
    """执行一个管理端动作并写入审计日志。

    **理由必填** —— 与既有高影响动作口径一致（设计书 §7.2.2）。
    """
    _require_admin(ctx)
    trimmed = payload.reason.strip()
    if not trimmed:
        raise HTTPException(status_code=422, detail="高影响操作必须填写处理理由。")

    event = record_audit(
        db,
        actor_type="user",
        actor_id=ctx.user_id,
        action=payload.action,
        target_type=payload.target_type,
        target_id=payload.target_id or None,
        reason=trimmed,
        result=payload.result or "已执行",
        case_no=payload.case_no or None,
    )
    return {"id": event.id, "action": payload.action, "result": event.result}


# ═════════════════════════════════════════════════════════════
# Agent 平台配置
# ═════════════════════════════════════════════════════════════
@router.get("/agents/config")
def get_agent_configs(ctx: RequiredUser, db: DbSession) -> dict[str, Any]:
    """Agent 的运行配置（阈值 / 启停 / 适用范围）。"""
    _require_admin(ctx)
    rows = db.execute(select(AgentConfig).order_by(AgentConfig.agent_key)).scalars().all()
    return {
        "total": len(rows),
        "items": [
            {
                "agent_key": c.agent_key,
                "enabled": bool(c.enabled),
                "threshold": c.threshold,
                "scope": c.scope,
                "note": c.note or "",
                "updated_by": c.updated_by,
                "updated_at": c.updated_at.isoformat() if c.updated_at else None,
            }
            for c in rows
        ],
    }


class AgentConfigUpdate(BaseModel):
    """Agent 配置更新。

    **阈值是高影响参数** —— 下调意味着更多内容转人工复核，
    上调意味着更多内容由 Agent 直接放行（设计书 §5.7 的取舍）。
    所以必须带理由、必须写审计。
    """

    enabled: bool | None = None
    threshold: float | None = Field(default=None, ge=0.0, le=1.0)
    scope: str | None = Field(default=None, max_length=255)
    note: str | None = Field(default=None, max_length=2000)
    reason: str = Field(min_length=1, max_length=2000, description="调整依据，不可为空")


@router.put("/agents/config/{agent_key}")
def update_agent_config(
    agent_key: str,
    payload: AgentConfigUpdate,
    ctx: RequiredUser,
    db: DbSession,
) -> dict[str, Any]:
    """更新 Agent 配置并写审计。"""
    _require_admin(ctx)
    cfg = db.get(AgentConfig, agent_key)
    if cfg is None:
        raise HTTPException(status_code=404, detail="Agent 配置不存在")

    before = {
        "enabled": bool(cfg.enabled),
        "threshold": cfg.threshold,
        "scope": cfg.scope,
    }
    if payload.enabled is not None:
        cfg.enabled = payload.enabled
    if payload.threshold is not None:
        cfg.threshold = payload.threshold
    if payload.scope is not None:
        cfg.scope = payload.scope
    if payload.note is not None:
        cfg.note = payload.note
    cfg.updated_by = ctx.user_id
    db.flush()
    db.refresh(cfg)

    after = {"enabled": bool(cfg.enabled), "threshold": cfg.threshold, "scope": cfg.scope}
    record_audit(
        db,
        actor_type="user",
        actor_id=ctx.user_id,
        action="agent.config_update",
        target_type="agent",
        target_id=agent_key,
        reason=payload.reason,
        result=f"{before} → {after}",
    )
    return {
        "agent_key": cfg.agent_key,
        "enabled": bool(cfg.enabled),
        "threshold": cfg.threshold,
        "scope": cfg.scope,
        "note": cfg.note or "",
        "updated_at": cfg.updated_at.isoformat() if cfg.updated_at else None,
    }
