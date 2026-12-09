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

from app.api.deps import DbSession, RequiredUser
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
from app.models.resources import Resource, ResourceOfficialNotice
from app.models.users import User
from app.services.audit_service import record_audit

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
            "open_feedback": count(AgentFeedback, AgentFeedback.status == "new"),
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
            "resolution_note": f.resolution_note or "",
            "user_id": f.user_id,
            "created_at": f.created_at.isoformat() if f.created_at else None,
        }
        for f in rows
    ]
    return {"total": len(items), "items": items, "limit": limit, "offset": offset}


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

    appeal_by_case = {
        a.case_id: a
        for a in db.execute(select(Appeal)).scalars().all()
    }

    items = []
    for r in rows:
        appeal = appeal_by_case.get(r.target_id)
        items.append(
            {
                "report_id": r.id,
                "reporter_id": r.reporter_id,
                "target_type": r.target_type,
                "target_id": r.target_id,
                "reason": r.reason,
                "status": r.status,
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
                "updated_at": (current.created_at if current else r.created_at).isoformat()
                if (current.created_at if current else r.created_at)
                else None,
            }
        )
    return {"total": len(items), "items": items}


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
        "generated_at": datetime.now().isoformat(),
    }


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
    db.commit()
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
