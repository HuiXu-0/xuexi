"""审核接口。

对应设计书 §5.9。

关键设计：
- `POST /api/moderation/check` —— 创建案件并执行审核分析，
  领域服务按决策表推进内容状态；
- 人工复核走 `/review`，并与自动审核共同校验内容版本。
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.api.deps import CurrentUser, DbSession, RequiredUser
from app.core.envelope import AgentEnvelope, envelope, safe_fallback
from app.core.errors import PermissionDenied
from app.models.moderation import Appeal, ModerationCase, ModerationReview
from app.models.resources import Resource
from app.services import agent_llm
from app.services import moderation_service as svc
from app.services import note_version_service
from app.services.audit_service import record_audit

router = APIRouter(prefix="/api/moderation", tags=["moderation"])
AGENT_KEY = "moderation_agent"


def _queue_item_payload(db: DbSession, case: ModerationCase) -> dict[str, Any]:
    """组装审核队列条目展示字段（供教师/管理员列表共用）。"""
    snapshot = json.loads(case.snapshot or "{}")
    title = (
        snapshot.get("title")
        or snapshot.get("name")
        or f"{case.content_type} ({case.content_id})"
    )
    snippet = (
        snapshot.get("summary")
        or snapshot.get("body")
        or snapshot.get("description")
        or snapshot.get("content")
        or ""
    )
    last_decision = case.decisions[-1] if case.decisions else None
    reviews = (
        db.query(ModerationReview)
        .filter(ModerationReview.case_id == case.id)
        .order_by(ModerationReview.created_at.asc())
        .all()
    )
    return {
        "case_id": case.id,
        "content_type": case.content_type,
        "content_id": case.content_id,
        "content_version": case.content_version,
        "status": case.status,
        "submitter_id": case.submitter_id,
        "created_at": case.created_at.isoformat(),
        "title": str(title),
        "snippet": str(snippet)[:200],
        "agent_decision": last_decision.decision if last_decision else None,
        "risk_categories": json.loads(last_decision.risk_categories or "[]")
        if last_decision
        else [],
        "risk_level": last_decision.risk_level if last_decision else "low",
        "reasoning": last_decision.reasoning if last_decision else None,
        "produced_by": last_decision.produced_by if last_decision else None,
        "history": [
            {
                "time": r.created_at.isoformat()[:16].replace("T", " "),
                "actor": r.reviewer_id or r.reviewer_type,
                "action": r.action,
                "detail": r.reason,
            }
            for r in reviews
        ],
    }


class CheckRequest(BaseModel):
    """提交审核检查。

    content_type / content_id / content_version / snapshot 描述被审内容。

    **没有 submitter_id 字段** —— 提交人一律取当前登录用户。
    早前这个字段是客户端可写的，且优先于登录用户，
    于是学生可以伪造 submitter_id 把案件归属到别人名下
    （2026-12-01 实测确认）。
    """

    content_type: str
    content_id: str
    content_version: int = 1
    snapshot: dict[str, Any] = Field(default_factory=dict)


class ReviewRequest(BaseModel):
    """人工处置。

    **reason 对「退回修改」「拒绝」是必填的**（设计书 §5.9、
    产品设计书 §6.4「拒绝并说明理由」）。
    """

    action: str
    reason: str = ""


class AppealRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    reason: str = Field(min_length=5, max_length=4000)


@router.post("/cases/{case_id}/appeal", status_code=201)
def create_appeal(
    case_id: str,
    payload: AppealRequest,
    ctx: RequiredUser,
    db: DbSession,
) -> dict[str, Any]:
    """内容提交者对拒绝或退回决定提出申诉。"""
    case = db.execute(
        select(ModerationCase)
        .where(ModerationCase.id == case_id)
        .with_for_update()
    ).scalar_one_or_none()
    if case is None:
        raise HTTPException(status_code=404, detail="审核案件不存在")
    if case.submitter_id != ctx.user_id:
        raise HTTPException(status_code=403, detail="只有该内容的提交者可以申诉")
    if case.status not in {"rejected", "returned_to_author"}:
        raise HTTPException(status_code=409, detail="当前审核状态不支持提交申诉")

    pending = db.execute(
        select(Appeal.id).where(
            Appeal.case_id == case_id,
            Appeal.status == "submitted",
        )
    ).scalar_one_or_none()
    if pending:
        raise HTTPException(status_code=409, detail="该案件已有一条待处理申诉")

    appeal = Appeal(
        id=f"ap_{uuid.uuid4().hex[:12]}",
        case_id=case_id,
        appellant_id=ctx.user_id,
        reason=payload.reason.strip(),
        status="submitted",
        created_at=datetime.now(),
    )
    db.add(appeal)
    case.status = "appealed"
    db.flush()
    record_audit(
        db,
        actor_type="user",
        actor_id=ctx.user_id,
        action="moderation.appeal.submit",
        target_type=case.content_type,
        target_id=case.content_id,
        reason=payload.reason.strip()[:200],
        result="申诉已提交，等待管理员复核",
        case_no=case_id,
    )
    return {
        "appeal_id": appeal.id,
        "case_id": case_id,
        "status": appeal.status,
        "created_at": appeal.created_at.isoformat(),
    }


@router.get("/appeals/mine")
def list_my_appeals(ctx: RequiredUser, db: DbSession) -> dict[str, Any]:
    rows = db.execute(
        select(Appeal)
        .where(Appeal.appellant_id == ctx.user_id)
        .order_by(Appeal.created_at.desc())
        .limit(100)
    ).scalars().all()
    return {
        "total": len(rows),
        "items": [
            {
                "appeal_id": row.id,
                "case_id": row.case_id,
                "reason": row.reason,
                "status": row.status,
                "resolution_note": row.resolution_note or "",
                "created_at": row.created_at.isoformat() if row.created_at else None,
                "reviewed_at": row.reviewed_at.isoformat() if row.reviewed_at else None,
            }
            for row in rows
        ],
    }


@router.get("/cases/mine")
def list_my_cases(ctx: RequiredUser, db: DbSession) -> dict[str, Any]:
    """列出当前用户提交的审核案件，供个人中心展示申诉入口。"""
    rows = db.execute(
        select(ModerationCase)
        .where(ModerationCase.submitter_id == ctx.user_id)
        .order_by(ModerationCase.created_at.desc())
        .limit(100)
    ).scalars().all()
    # 只展示本次退回/拒绝的理由，不把早期处置或内部备注当作当前决定。
    actionable = {c.id: c.status for c in rows if c.status in {"rejected", "returned_to_author"}}
    reasons = {}
    if actionable:
        reviews = db.scalars(
            select(ModerationReview)
            .where(ModerationReview.case_id.in_(actionable), ModerationReview.action.in_(("return", "reject")))
            .order_by(ModerationReview.created_at.desc(), ModerationReview.id.desc())
        )
        for review in reviews:
            expected = "reject" if actionable[review.case_id] == "rejected" else "return"
            if review.action == expected:
                reasons.setdefault(review.case_id, review.reason)
        for case in rows:
            if case.status == "rejected" and case.id not in reasons:
                reasons[case.id] = next(
                    (d.reasoning for d in case.decisions if d.decision == "REJECT"), ""
                )
    return {
        "total": len(rows),
        "items": [
            {
                "case_id": row.id,
                "content_type": row.content_type,
                "content_id": row.content_id,
                "reason": reasons.get(row.id) or "",
                "status": row.status,
                "created_at": row.created_at.isoformat() if row.created_at else None,
            }
            for row in rows
        ],
    }


@router.post("/check", response_model=AgentEnvelope)
def check(payload: CheckRequest, ctx: RequiredUser, db: DbSession) -> AgentEnvelope:
    """锁定当前版本，复用同版案件；审核内容只取自数据库。"""
    from app.services.permission_service import assert_can_publish

    assert_can_publish(db, ctx)
    resource = db.get(Resource, payload.content_id, with_for_update=True, populate_existing=True)
    if resource is None:
        raise HTTPException(status_code=404, detail="被审内容不存在")
    if not ctx.is_admin and resource.author_id != ctx.user_id:
        raise HTTPException(status_code=403, detail="只能提交自己创建的内容进行审核。")
    if resource.resource_type != payload.content_type or resource.version != payload.content_version:
        raise HTTPException(status_code=409, detail="内容类型或版本已变化，请刷新后重试。")
    if resource.resource_type == "official_notice":
        raise HTTPException(status_code=409, detail="校级通知当前仅开放草稿。")

    # 同一资源行锁串行化建案；当前读避免 MySQL 一致性快照读不到并发提交。
    previous = db.scalar(select(ModerationCase).where(
        ModerationCase.content_type == resource.resource_type,
        ModerationCase.content_id == resource.id,
        ModerationCase.content_version == resource.version,
    ).order_by(ModerationCase.created_at.desc()).limit(1).with_for_update())
    if previous:
        return envelope(agent=AGENT_KEY, status={
            "approved": "success", "rejected": "failed", "returned_to_author": "failed",
        }.get(previous.status, "pending_review"), data={
            "case_id": previous.id, "case_status": previous.status,
            "decision": {"approved": "ALLOW", "rejected": "REJECT"}.get(previous.status, "REVIEW"),
            "reused": True,
        })
    # 双版本：已发布笔记的修订稿保存在版本表里，不要求主表回到 draft
    work = note_version_service.current_work_version(db, resource)
    is_revision = (
        resource.resource_type == "platform_note"
        and work is not None
        and work.version == resource.version
        and work.state in ("draft", "returned")
    )
    if resource.status != "draft" and not (ctx.is_admin and resource.status == "published") and not is_revision:
        raise HTTPException(status_code=409, detail="仅可提交当前草稿。")
    if resource.resource_type == "platform_note" and is_revision:
        # 送审冻结修订稿快照；主表与已发布版本在审核通过前保持不变
        snapshot = note_version_service.version_snapshot(work)
    else:
        snapshot = svc.resource_snapshot(resource)
        if resource.resource_type == "platform_note":
            # 认证查询可能已经建立一致性快照；正文也要做当前读，不能混用新版本号与旧正文。
            from app.models.resources import ResourceNote
            note = db.get(ResourceNote, resource.id, with_for_update=True, populate_existing=True)
            if note is not None:
                snapshot["body"] = note.body
    resource.content_hash = svc.content_hash(json.dumps(snapshot, ensure_ascii=False, sort_keys=True))
    case = svc.create_case(
        db, content_type=resource.resource_type, content_id=resource.id,
        content_version=resource.version, snapshot=snapshot, submitter_id=ctx.user_id,
    )
    if resource.resource_type == "platform_note" and is_revision:
        work.state = "submitted"
        work.submitted_at = datetime.now()
        db.commit()

    # 语义分析器接入真实模型（设计书 §5.6）。
    # 模型不可用时 analyze_case 内部会捕获并走安全降级 —— **不默认放行**。
    def llm_analyzer(fields: dict[str, str]) -> dict[str, Any]:
        return agent_llm.analyze_content(db, fields, user_id=ctx.user_id)

    decision = svc.analyze_case(db, case, llm_analyzer=llm_analyzer)

    warnings: list[str] = []
    if decision.produced_by == "rule_engine" and decision.decision == "REVIEW":
        warnings.append(
            "语义分析服务当前不可用，已按安全策略暂缓发布，不默认放行。"
        )
        return safe_fallback(
            AGENT_KEY,
            "语义分析服务不可用，内容已转人工复核。",
            case_id=case.id,
            case_status=case.status,
            decision=decision.decision,
            actual_behavior="内容已暂缓发布，等待人工复核",
        )

    return envelope(
        agent=AGENT_KEY,
        # 设计书 §8.2 / §8.2.1：
        #   ALLOW  → success        （正常通过）
        #   REVIEW → pending_review （需人工复核）
        #   REJECT → failed         （**内容被拒**）
        # 早前只有 REVIEW 与 success 两种，被拒的内容被报成「成功」——
        # 前端因此区分不出「通过」「被拒」「服务挂了」三件事。
        status={
            "ALLOW": "success",
            "REVIEW": "pending_review",
            "REJECT": "failed",
        }.get(decision.decision, "success"),
        data={
            "case_id": case.id,
            "decision": decision.decision,
            "risk_categories": json.loads(decision.risk_categories or "[]"),
            "risk_level": decision.risk_level,
            "evidence": json.loads(decision.evidence or "[]"),
            "uncertainty_reasons": json.loads(decision.uncertainty_reasons or "[]"),
            "rule_hits": json.loads(decision.rule_hits or "[]"),
            "reasoning": decision.reasoning,
            "rule_version": decision.rule_version,
            "model_version": decision.model_version,
            "case_status": case.status,
            "requires_human_review": decision.decision != "ALLOW",
        },
        warnings=warnings,
    )


@router.get("/cases/{case_id}")
def get_case(case_id: str, ctx: RequiredUser, db: DbSession) -> dict[str, Any]:
    """查看案件详情（含原始快照与规则版本，便于追溯）。"""
    case = db.get(ModerationCase, case_id)
    if case is None:
        raise HTTPException(status_code=404, detail="审核案件不存在")
    if not ctx.is_admin and case.submitter_id != ctx.user_id:
        if not ctx.is_teacher or not ctx.has_capability("reviewer"):
            raise HTTPException(status_code=403, detail="无权查看该案件")
        try:
            svc.assert_reviewer_scope(db, case, ctx.user_id or "")
        except PermissionDenied as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc

    return {
        "case_id": case.id,
        "content_type": case.content_type,
        "content_id": case.content_id,
        "content_version": case.content_version,
        "content_hash": case.content_hash,
        "snapshot": json.loads(case.snapshot or "{}"),
        "status": case.status,
        "submitter_id": case.submitter_id,
        "assigned_reviewer_id": case.assigned_reviewer_id,
        "created_at": case.created_at.isoformat(),
        "decisions": [
            {
                "decision": d.decision,
                "risk_categories": json.loads(d.risk_categories or "[]"),
                "risk_level": d.risk_level,
                "evidence": json.loads(d.evidence or "[]"),
                "rule_hits": json.loads(d.rule_hits or "[]"),
                "reasoning": d.reasoning,
                "rule_version": d.rule_version,
                "model_version": d.model_version,
                "produced_by": d.produced_by,
                "created_at": d.created_at.isoformat(),
            }
            for d in case.decisions
        ],
    }


@router.post("/cases/{case_id}/review")
def review(
    case_id: str, payload: ReviewRequest, ctx: RequiredUser, db: DbSession
) -> dict[str, Any]:
    """人工处置。

    **这是唯一能改变内容状态的入口**（设计书 §5.9）。
    教师的动作会被限制在 §5.12 的 5 种之内，且校验授权范围。
    """
    case = db.get(ModerationCase, case_id)
    if case is None:
        raise HTTPException(status_code=404, detail="审核案件不存在")
    svc.lock_review_target(db, case)
    db.refresh(case, with_for_update=True)
    if case.status == "appealed":
        raise HTTPException(status_code=409, detail="申诉尚未裁决，请先完成申诉复核。")

    actor_type = "admin" if ctx.is_admin else "teacher"
    agent_decision = case.decisions[-1].decision if case.decisions else None

    try:
        result = svc.apply_review_action(
            db,
            case=case,
            actor_id=ctx.user_id or "",
            actor_type=actor_type,
            action=payload.action,
            reason=payload.reason,
            agent_decision=agent_decision,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc

    return result


@router.get("/admin/queue")
def admin_queue(
    ctx: RequiredUser,
    db: DbSession,
    status: str | None = None,
    content_type: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """管理员复核队列。

    **过滤在服务端按授权范围完成**（设计书 §5.12）。
    """
    if not ctx.is_admin:
        raise HTTPException(status_code=403, detail="仅平台管理员可访问全站队列")

    cases, total = svc.list_cases(
        db,
        status=status,
        content_type=content_type,
        limit=limit,
        offset=offset,
    )
    return {
        "total": total,
        "items": [_queue_item_payload(db, c) for c in cases],
    }


@router.get("/teacher/queue")
def teacher_queue(
    ctx: RequiredUser,
    db: DbSession,
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """教师待审核队列。

    只返回该教师**授权范围内**的案件（设计书 §5.12）。
    """
    scope = ctx.capability_scope("reviewer")
    if not ctx.has_capability("reviewer"):
        raise HTTPException(status_code=403, detail="未被授予内容审核职责")

    allowed_types = scope.get("resource_types") or []
    # 范围过滤必须在 **SQL 里、分页之前**完成。
    # 早前是「先按全站分页、再在 Python 里按范围筛」，
    # 于是范围外的案件把分页名额吃掉 —— 教师只能看到当页里恰好在范围内的部分，
    # 更早的案件永远翻不到，total 的语义也跟着错了。
    cases, total = svc.list_cases(
        db, status=status, content_types=allowed_types, limit=limit, offset=offset
    )
    return {
        "total": total,
        "scope": scope,
        "items": [_queue_item_payload(db, c) for c in cases],
    }
