"""用户反馈（设计书 §10.3 / §12.3）。

## 为什么要做

项目书 §10.3 要求有三类反馈入口：

| 归口 | 含义 | target_type |
|---|---|---|
| `agent_result` | 对 Agent 的判定不认同（误判 / 漏判 / 理由不对） | `agent_run` / `resource` |
| `platform_content` | 平台上的内容有问题（违规 / 错误 / 过时） | `resource` / `forum_post` |
| `feature_suggestion` | 功能建议 | `platform` |

`agent_feedback` 表早就建好了，字段也齐全
（分诊状态、原因码、严重程度、处理结论），
管理端的 `GET /api/admin/feedback` 也在读它 ——
但**没有创建接口**，前端也只有演示弹窗。
于是那张表永远是空的，反馈闭环从入口就断了。

## 分诊与留痕

§12.3：「反馈要能被分诊（triage），处理结论与原因码都要留痕。」

所以反馈一落库就是 `status="new"`（待分诊），
处理结论由管理端写入 `resolution_note` 与 `triaged_by`，
**反馈提交者无权自己改状态**。
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import DbSession, RequiredUser
from app.models.agent_ops import AgentFeedback
from app.services.audit_service import record_audit

router = APIRouter(prefix="/api/feedback", tags=["feedback"])

# ── 三类归口 ──
FEEDBACK_KINDS = ("agent_result", "platform_content", "feature_suggestion")

# ── 反馈类型（对 Agent 判定不认同时的细分）──
FEEDBACK_TYPES = ("false_positive", "false_negative", "wrong_reason", "other")

# ── 原因码 ──
REASON_CODES = (
    "content_inaccurate",
    "content_outdated",
    "content_violates_rules",
    "wrong_result",
    "missed_result",
    "bad_explanation",
    "feature_missing",
    "experience_issue",
    "bug_report",
    "other",
)

# ── 严重程度 ──
SEVERITIES = ("low", "medium", "high")

# 非 Agent 类反馈在 agent_name 字段里的占位值
#（那张表 agent_name 是非空列，而「功能建议」不属于任何 Agent）
PLATFORM_FEEDBACK_AGENT = "platform"

# 归口 → 默认的 target_type
KIND_TARGET_TYPE = {
    "agent_result": "agent_run",
    "platform_content": "resource",
    "feature_suggestion": "platform",
}


def _require_login(ctx) -> None:
    if not ctx.is_authenticated:
        raise HTTPException(status_code=401, detail="请先登录")


class FeedbackCreate(BaseModel):
    """提交一条反馈。"""

    model_config = ConfigDict(str_strip_whitespace=True)
    kind: str = Field(default="platform_content")
    target_id: str = Field(default="", max_length=64)
    target_type: str = Field(default="", max_length=32)
    feedback_type: str = Field(default="other")
    reason_code: str = Field(default="other")
    reason_text: str = Field(min_length=1, max_length=4000)
    severity: str = Field(default="low")
    agent_name: str = Field(default="", max_length=32)
    run_id: str = Field(default="", max_length=64)
    request_id: str = Field(default="", max_length=64)


@router.post("", status_code=201)
def create_feedback(
    payload: FeedbackCreate,
    ctx: RequiredUser,
    db: DbSession,
) -> dict[str, Any]:
    """提交反馈。

    一落库就是 `status="new"`（待分诊）——
    提交者无权自己标记「已处理」，那会绕过分诊流程。
    """
    _require_login(ctx)

    if payload.kind not in FEEDBACK_KINDS:
        raise HTTPException(
            status_code=400, detail=f"反馈归口只能是 {' / '.join(FEEDBACK_KINDS)}"
        )
    if payload.feedback_type not in FEEDBACK_TYPES:
        raise HTTPException(
            status_code=400, detail=f"反馈类型只能是 {' / '.join(FEEDBACK_TYPES)}"
        )
    if payload.reason_code not in REASON_CODES:
        raise HTTPException(
            status_code=400, detail=f"原因码只能是 {' / '.join(REASON_CODES)}"
        )
    if payload.severity not in SEVERITIES:
        raise HTTPException(
            status_code=400, detail=f"严重程度只能是 {' / '.join(SEVERITIES)}"
        )

    # 「对 Agent 判定的反馈」必须指明是哪个 Agent ——
    # 否则管理员拿到一条反馈都不知道该去看哪次运行。
    if payload.kind == "agent_result" and not payload.agent_name:
        raise HTTPException(status_code=400, detail="对 Agent 判定的反馈需要指明是哪个 Agent")

    agent_name = payload.agent_name or PLATFORM_FEEDBACK_AGENT
    target_type = payload.target_type or KIND_TARGET_TYPE[payload.kind]

    fid = f"fb_{uuid.uuid4().hex[:12]}"
    fb = AgentFeedback(
        id=fid,
        agent_name=agent_name,
        run_id=payload.run_id or None,
        request_id=payload.request_id or None,
        user_id=ctx.user_id,
        target_type=target_type,
        target_id=payload.target_id or "-",
        feedback_type=payload.feedback_type,
        reason_code=payload.reason_code,
        reason_text=payload.reason_text.strip(),
        matched_rule_id=None,
        rule_version=None,
        severity=payload.severity,
        status="new",
        triaged_by=None,
        triaged_at=None,
        resolution_note=None,
        created_at=datetime.now(),
    )
    db.add(fb)
    # 与 record_audit 在同一个事务中提交，写审计失败时不遗留孤立反馈。
    db.flush()

    record_audit(
        db,
        actor_type="user",
        actor_id=ctx.user_id,
        action="feedback.submit",
        target_type="agent_feedback",
        target_id=fid,
        reason=payload.reason_text.strip()[:200],
        result=f"{payload.kind} → new",
    )

    return {
        "feedback_id": fid,
        "kind": payload.kind,
        "status": "new",
        "target_type": target_type,
        "created_at": fb.created_at.isoformat(),
        "message": "反馈已提交，管理员会分诊处理。",
    }


@router.get("/mine")
def list_my_feedback(ctx: RequiredUser, db: DbSession) -> dict[str, Any]:
    """我提交过的反馈与处理进度。"""
    _require_login(ctx)

    rows = db.execute(
        select(AgentFeedback)
        .where(AgentFeedback.user_id == ctx.user_id)
        .order_by(AgentFeedback.created_at.desc())
        .limit(100)
    ).scalars().all()

    return {
        "total": len(rows),
        "items": [
            {
                "feedback_id": f.id,
                "kind": feedback_kind(f),
                "agent_name": f.agent_name,
                "target_type": f.target_type,
                "target_id": f.target_id,
                "feedback_type": f.feedback_type,
                "reason_code": f.reason_code,
                "reason_text": f.reason_text or "",
                "severity": f.severity,
                "status": f.status,
                "resolution_note": f.resolution_note or "",
                "created_at": f.created_at.isoformat() if f.created_at else None,
                "triaged_at": f.triaged_at.isoformat() if f.triaged_at else None,
            }
            for f in rows
        ],
    }


def feedback_kind(f: AgentFeedback) -> str:
    """从记录反推归口。

    表里存的是 `target_type`，而前端要的是「用户视角的归口」
    （Agent 结果 / 平台内容 / 功能建议）。
    """
    if f.agent_name and f.agent_name != PLATFORM_FEEDBACK_AGENT:
        return "agent_result"
    if f.target_type == "platform":
        return "feature_suggestion"
    return "platform_content"
