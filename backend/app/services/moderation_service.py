"""审核流程服务。

对应设计书 §5.4 的流水线与 §5.7 的决策表。

**核心原则：模型分析结果与内容状态流转分离**（设计书 §5.7）。
Agent 只产生建议；状态变更由本服务在确认权限、案件状态和操作理由后执行。

决策表（设计书 §5.7）：
    未命中规则、语义风险低        → ALLOW
    语义不确定或存在争议        → REVIEW
    明确命中已启用的硬性规则    → REJECT
    模型超时/格式错误/服务异常  → FAILED_SAFE / REVIEW（暂缓发布，不默认放行）
    附件未扫描                  → 按附件策略处理，明确显示未检查范围
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.core.errors import ConflictError, SafeFallbackRequired, ValidationFailed
from app.models.moderation import (
    ModerationCase,
    ModerationDecision,
    ModerationReview,
    ModerationRule,
)
from app.models.resources import Resource
from app.services import note_version_service
from app.services.audit_service import record_audit
from app.services.notification_service import notify
from app.services.moderation_rules import (
    DeterministicResult,
    RuleHit,
    check_deterministic,
    get_enabled_rules,
)

_settings = get_settings()


def _active_model_name(db: Session | None = None) -> str | None:
    """当前生效的模型服务与模型名，写进决策记录做归因。

    模型服务是管理员可切换的（llm_providers 表），所以这里动态取，
    不能用环境变量里那个固定的 llm_model。
    """
    try:
        from app.services.llm_service import get_active_provider

        if db is not None:
            provider = get_active_provider(db)
        else:
            with SessionLocal() as tmp_db:
                provider = get_active_provider(tmp_db)
        if provider is None:
            return None
        return f"{provider.code}:{provider.default_model}"
    except Exception:
        return None

# ── 教师处置动作（产品设计书 §6.4，5 种）────────────────────
TEACHER_ACTIONS = {
    "approve": ("通过", "published"),
    "return": ("退回修改", "returned"),
    "defer": ("暂缓并转交", None),  # 状态不变，案件转交
    "hide": ("隐藏待核实", "hidden"),
    "reject": ("拒绝并说明理由", "removed"),
}

# 管理员处置动作（额外含账号与规则类操作，但那些走别的接口）
ADMIN_CONTENT_ACTIONS = {
    **TEACHER_ACTIONS,
    "dismiss": ("举报不成立", None),
    "restore": ("恢复内容", "published"),
}

# 案件状态 → 允许对它执行的动作（设计书 §10.6.2 并发控制）
#
# 早前的 `apply_review_action` 只读不写 `case.status` 作为前置条件，
# 于是已被 dismiss 关闭的案件能被再次 approve、已被 reject 的内容能被
# 重新置为 published。这里给出明确的迁移表。
CASE_STATUS_TRANSITIONS: dict[str, set[str]] = {
    "created": set(TEACHER_ACTIONS),
    "analyzing": set(TEACHER_ACTIONS),
    "pending_human_review": set(TEACHER_ACTIONS),
    "returned_to_author": {"approve", "defer", "hide", "reject"},
    "approved": {"dismiss", "restore", "hide"},
    "rejected": {"restore", "dismiss"},
    "closed": set(),
    "transferred": set(TEACHER_ACTIONS),
    "appealed": set(),  # 仅允许专用申诉接口推进
    "appeal_rejected": set(),
    "failed_safe": set(TEACHER_ACTIONS),
}


def content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:32]


def resource_snapshot(resource: Resource) -> dict[str, str]:
    """模型、人工审核与版本绑定共用持久化内容，不接收客户端快照。"""
    body = resource.summary or ""
    if resource.note:
        body = resource.note.body
    elif resource.project_case:
        body = "\n".join(filter(None, [resource.project_case.project_goal,
                                     resource.project_case.implementation_summary]))
    elif resource.notice:
        body = resource.notice.body
    url = resource.external.url if resource.external else resource.source_url
    if resource.competition:
        url = resource.competition.official_url or url
    return {"title": resource.title, "summary": resource.summary or "", "body": body or "",
            "url": url or "", "source_note": resource.source_note or "",
            "visibility": resource.visibility, "license_code": resource.license_code}


def create_case(
    db: Session,
    *,
    content_type: str,
    content_id: str,
    content_version: int,
    snapshot: dict[str, Any],
    submitter_id: str | None,
    trace_id: str | None = None,
) -> ModerationCase:
    """创建审核案件 + 内容快照。

    **案件绑定内容版本与哈希** —— 防止审核旧版本后误放新版本（设计书 §7.3）。
    """
    snapshot_text = json.dumps(snapshot, ensure_ascii=False, sort_keys=True)
    if len(snapshot_text.encode()) > 65535:
        raise ValidationFailed("内容快照超出存储上限，请缩短正文或摘要。")
    case = ModerationCase(
        id=f"MOD-{uuid.uuid4().hex[:12].upper()}",
        content_type=content_type,
        content_id=content_id,
        content_version=content_version,
        content_hash=content_hash(snapshot_text),
        snapshot=snapshot_text,
        submitter_id=submitter_id,
        status="created",
        created_at=datetime.now(),
        updated_at=datetime.now(),
    )
    db.add(case)
    db.commit()
    db.refresh(case)
    return case


def analyze_case(
    db: Session,
    case: ModerationCase,
    *,
    llm_analyzer=None,
    trace_id: str | None = None,
) -> ModerationDecision:
    """执行审核分析并落决策记录。

    `llm_analyzer` 是可注入的语义分析器（签名：fields -> dict）。
    没传或 LLM 未配置时，走安全降级：**暂缓发布，不默认放行**
    （设计书 §9.4 的失败安全策略）。
    """
    snapshot = json.loads(case.snapshot or "{}")
    fields: dict[str, str] = {
        k: str(v) for k, v in snapshot.items() if isinstance(v, str)
    }

    db.refresh(case, with_for_update=True)
    if case.status != "created":
        raise ConflictError("案件已经处理，不能重复分析。")
    case.status = "analyzing"
    db.commit()

    # ── 第一步：确定性规则 ──
    det = check_deterministic(db, fields=fields, submitter_id=case.submitter_id)

    # ── 第二步：语义分析 ──
    # 模型是否可用由「有没有可用的模型服务」决定，而不是环境变量 ——
    # 现在模型服务是**管理员在界面上可切换**的（存在 llm_providers 表）。
    # 分析器本身在没配好服务时会抛异常，被这里捕获后走安全降级。
    semantic: dict[str, Any] = {}
    semantic_available = llm_analyzer is not None
    if semantic_available:
        try:
            semantic = llm_analyzer(fields)
            if not isinstance(semantic, dict) or not semantic:
                semantic_available = False
        except Exception:
            semantic = {}
            semantic_available = False

    # ── 第三步：决策 ──
    if det.hard_fail:
        # 明确命中已启用的硬性规则 → 自动拒绝（设计书 §5.7）
        decision_name = "REJECT"
    elif not semantic_available:
        # 安全降级：模型不可用 → 暂缓发布，不默认放行
        decision_name = "REVIEW"
    elif semantic.get("recommendation") == "reject":
        #
        # **模型说 reject 不等于能自动拒绝**（设计书 §5.7）：
        # 「自动拒绝只允许用于经过平台确认、可解释、可测试的硬规则。
        # 其余模型判断默认 REVIEW。」
        #
        # 早前这里只要模型带证据就自动拒 —— 于是模型一次误判，
        # 案件直接进终态 rejected，教师再也救不回来，内容永远发不出去。
        decision_name = "REVIEW"
    elif semantic.get("recommendation") == "review":
        decision_name = "REVIEW"
    else:
        decision_name = "ALLOW"

    # ── 案件状态 + 内容状态 ──
    #
    # 早前这里只改案件状态、**从不改内容状态** ——
    # 于是 ALLOW 的内容永远卡在 draft（案件 approved 了，内容却发不出去），
    # REJECT 的内容也还挂着 draft。
    # 设计书 §5.7：ALLOW「由业务服务推进发布」、REJECT「向作者展示原因与修改/申诉入口」。
    # 模型调用期间不持有锁；返回后与建案统一按“资源 → 案件”顺序锁定。
    lock_review_target(db, case)
    db.refresh(case, with_for_update=True)
    if case.status != "analyzing":
        raise ConflictError("案件已由其他审核人处理，请刷新查看。")
    try:
        resource = _target_resource(db, case)
    except ConflictError:
        # 过期任务不应一直留在分析队列，更不能作用于当前稿。
        case.status = "closed"
        case.updated_at = datetime.now()
        db.commit()
        raise
    if decision_name == "ALLOW":
        case.status = "approved"
        if resource is not None:
            # 笔记双版本：通过的是「案件绑定的那一版」，把它写入主表成为新的已发布版；
            # 旧数据（没有版本记录）仍按草稿转发布处理。
            published_version = note_version_service.try_publish_submitted(db, resource, case)
            if not published_version and resource.status == "draft":
                resource.status = "published"
                resource.published_at = resource.published_at or datetime.now()
    elif decision_name == "REJECT":
        # 被拒的案件必须离开 analyzing ——
        # 否则它会一直挂在教师的待处理队列里，永远不会被流转出去。
        case.status = "rejected"
        if resource is not None:
            version = (
                note_version_service.get_version(db, resource.id, case.content_version)
                if resource.resource_type == "platform_note"
                else None
            )
            if version is not None and version.state == "submitted":
                version.state = "rejected"
                # 已发布过第 1 版的：拒绝只影响这次修订，已发布版继续展示
                if not resource.published_version and resource.status == "draft":
                    resource.status = "removed"
            elif resource.status == "draft":
                resource.status = "removed"
    elif decision_name == "REVIEW":
        case.status = "pending_human_review"
        if resource is not None and resource.status == "draft" and resource.content_hash:
            resource.status = "review"


    # ── 第四步：落决策记录 ──
    decision = ModerationDecision(
        id=str(uuid.uuid4()),
        case_id=case.id,
        decision=decision_name,
        risk_categories=json.dumps(semantic.get("risk_categories", []), ensure_ascii=False),
        risk_level=semantic.get("risk_level", "low"),
        evidence=json.dumps(
            det.hits[0].evidence if det.hits else semantic.get("evidence", []),
            ensure_ascii=False,
        ),
        uncertainty_reasons=json.dumps(
            semantic.get("uncertainty_reasons", []), ensure_ascii=False
        ),
        rule_hits=json.dumps(
            [
                {
                    "rule_id": h.rule_id,
                    "rule_version": h.rule_version,
                    "rule_name": h.rule_name,
                    "matched": h.matched,
                    "detail": h.detail,
                }
                for h in det.hits
            ],
            ensure_ascii=False,
        ),
        reasoning=semantic.get("reasoning") or (det.hard_fail_detail if det.hard_fail else ""),
        rule_version=";".join(sorted({h.rule_version for h in det.hits if h.rule_version})),
        model_version=_active_model_name(db) if semantic_available else None,
        prompt_version=semantic.get("prompt_version"),
        confidence=semantic.get("confidence"),
        produced_by="agent" if semantic_available else "rule_engine",
        created_at=datetime.now(),
    )
    db.add(decision)
    case.updated_at = datetime.now()
    db.commit()
    db.refresh(decision)
    return decision


def _is_explainable(semantic: dict[str, Any]) -> bool:
    """判断语义拒绝是否「明确且可解释」。

    设计书 §5.7：「自动拒绝只允许用于经过平台确认、可解释、可测试的硬规则。
    其余模型判断默认 REVIEW。」

    所以模型说 reject 不等于能自动 reject —— 必须有证据片段，
    且证据必须能在原文中定位（设计书 §5.6）。
    """
    evidence = semantic.get("evidence") or []
    if not evidence:
        return False
    return all(e.get("text_span") for e in evidence)


def apply_review_action(
    db: Session,
    *,
    case: ModerationCase,
    actor_id: str,
    actor_type: str,
    action: str,
    reason: str,
    agent_decision: str | None = None,
    trace_id: str | None = None,
) -> dict[str, Any]:
    """执行人工处置。

    **这是唯一能改变内容状态的地方**（设计书 §5.9：
    「模型分析结果与内容状态流转必须分开」）。

    高影响动作（退回、拒绝）必须带理由。
    """
    allowed = ADMIN_CONTENT_ACTIONS if actor_type == "admin" else TEACHER_ACTIONS
    if action not in allowed:
        raise ValueError(f"不支持的处置动作：{action}")

    label, target_status = allowed[action]

    if action in ("return", "reject") and not reason.strip():
        raise ValueError(f"{label}必须填写理由")

    # 案件状态前置校验（设计书 §10.6.2）
    # 早前没有这道闸：已 dismiss 关闭的案件能被再次 approve，
    # 已被 reject 的内容能被重新置为 published。
    permitted = CASE_STATUS_TRANSITIONS.get(case.status)
    if permitted is None:
        raise ValueError(f"案件处于未知状态（{case.status}），无法处置。")
    if action not in permitted:
        raise ValueError(
            f"案件当前状态（{case.status}）不允许执行「{label}」操作。"
        )

    # 教师审核必须校验授权范围（设计书 §5.12）
    if actor_type == "teacher":
        _assert_reviewer_scope(db, case, actor_id)

    resource = _target_resource(db, case)
    overrode = bool(agent_decision and agent_decision != {"approve": "ALLOW", "reject": "REJECT"}.get(action, agent_decision))
    review = ModerationReview(
        id=str(uuid.uuid4()),
        case_id=case.id,
        reviewer_id=actor_id,
        reviewer_type=actor_type,
        action=action,
        reason=reason,
        overrode_agent=overrode,
        created_at=datetime.now(),
    )
    db.add(review)

    # ── 状态流转 ──
    if action == "defer":
        case.status = "transferred"
    elif action == "dismiss":
        case.status = "closed"
    elif action == "approve":
        case.status = "approved"
    elif action == "return":
        case.status = "returned_to_author"
    elif action == "reject":
        case.status = "rejected"
    elif action == "hide":
        case.status = "pending_human_review"
    elif action == "restore":
        case.status = "approved"

    version = None
    if resource is not None and resource.resource_type == "platform_note" and case.content_version:
        version = note_version_service.get_version(db, resource.id, case.content_version)

    if resource is not None and target_status:
        if version is not None and version.state == "submitted":
            if action == "approve":
                # 通过的是案件绑定的那一版：写入主表成为已发布版，旧版标 superseded
                note_version_service.apply_published(db, resource, version)
                target_status = "published"
            elif action == "return":
                version.state = "returned"
                if not resource.published_version:
                    resource.status = target_status
            elif action == "reject":
                version.state = "rejected"
                if not resource.published_version:
                    resource.status = target_status
            else:
                resource.status = target_status
                if target_status == "published" and not resource.published_at:
                    resource.published_at = datetime.now()
        else:
            resource.status = target_status
            # 发布时间：审核通过时补上。
            #
            # 早前这里只改 status，不写 published_at —— 审核通过的内容
            # 在卡片上就没有发布时间（而「已发布」的内容是按这个字段算的）。
            if target_status == "published" and not resource.published_at:
                resource.published_at = datetime.now()

    case.updated_at = datetime.now()

    # 通知内容作者（设计书 §10.5）：审核结论要送达本人。
    # 与业务同一事务 —— record_audit 里 commit 会把这条一起落库。
    if resource is not None and resource.author_id:
        link = {
            "platform_note": "/notes",
            "competition": "/competitions",
            "project_case": "/cases",
        }.get(resource.resource_type, "/resources")
        notice_titles = {
            "approve": "内容已通过审核并发布",
            "reject": "内容未通过审核",
            "return": "内容已退回修改",
            "hide": "内容已下架",
            "restore": "内容已恢复展示",
        }
        if action in notice_titles:
            notify(
                db,
                user_id=resource.author_id,
                kind="moderation_result",
                title=(
                    f"{notice_titles[action]}：{resource.title}"
                    + (
                        f"（第 {case.content_version} 版）"
                        if resource.resource_type == "platform_note" and case.content_version
                        else ""
                    )
                ),
                body=(reason or "").strip() or f"案件 {case.id} 已处理。",
                link=link,
                ref_type="resource",
                ref_id=resource.id,
                dedupe_key=f"moderation:{case.id}:{action}",
            )

    record_audit(
        db,
        actor_type="user",
        actor_id=actor_id,
        action=f"moderation.{action}",
        target_type=case.content_type,
        target_id=case.content_id,
        reason=reason,
        result=f"{label}，案件状态 {case.status}",
        case_no=case.id,
        trace_id=trace_id,
    )

    return {
        "case_id": case.id,
        "action": action,
        "action_label": label,
        "case_status": case.status,
        "content_status": resource.status if resource is not None else None,
    }


def assert_reviewer_scope(db: Session, case: ModerationCase, reviewer_id: str) -> None:
    """公开入口：校验审核者对该案件的授权范围。

    读路径（查看案件详情）与写路径（执行处置）都要用它 ——
    早前只有写路径校验，读路径只看「是不是教师」，
    于是范围外的案件能被直接按 ID 读到完整快照。
    """
    _assert_reviewer_scope(db, case, reviewer_id)


def _assert_reviewer_scope(db: Session, case: ModerationCase, reviewer_id: str) -> None:
    """校验教师审核者在授权范围内（设计书 §5.12）。

    范围必须在**后端**校验 —— 不能把全站案件取出来再在前端过滤。
    """
    from app.core.errors import PermissionDenied
    from app.models.users import UserCapability

    cap = db.execute(
        select(UserCapability).where(
            UserCapability.user_id == reviewer_id,
            UserCapability.code == "reviewer",
            UserCapability.revoked_at.is_(None),
        )
    ).scalar_one_or_none()

    if cap is None:
        raise PermissionDenied("当前用户未被授予内容审核职责。")

    scope = cap.scope_grant
    if scope is None:
        raise PermissionDenied("审核授权缺少范围限定，等同于全站审核。")

    # **范围为空 = 没有任何审核权**，不是「全站审核权」。
    #
    # 早前的写法是 `if allowed_types and ...` —— 范围为空时短路跳过检查，
    # 于是拿到空作用域的审核人可以处置**任何**内容类型。
    # 而同一份代码库里另两处对「空范围」给出相反语义：
    #   permission_service.require_resource_type_in_scope() → 空 → 拒绝
    #   api/v1/moderation.teacher_queue 的过滤           → 空 → 看不到任何案件
    # 三种语义里实际生效的是最宽松的那个 —— 现在统一成「拒绝」。
    allowed_types = [t for t in (scope.resource_types or "").split(",") if t]
    if not allowed_types:
        raise PermissionDenied("审核授权未指定可审核的内容类型，不能执行审核处置。")
    if case.content_type not in allowed_types:
        raise PermissionDenied("该案件不在您的审核授权范围内。")


def lock_review_target(db: Session, case: ModerationCase) -> None:
    db.execute(select(Resource.id).where(Resource.id == case.content_id).with_for_update()).first()


def _target_resource(db: Session, case: ModerationCase) -> Resource | None:
    """找到案件对应的资源（若审核对象是资源类型）。"""
    if case.content_type in (
        "platform_note",
        "external_resource",
        "project_case",
        "competition",
        "official_notice",
    ):
        row = db.get(Resource, case.content_id, with_for_update=True, populate_existing=True)
        if row is None or row.resource_type != case.content_type:
            raise ConflictError("被审资源已不存在或类型不一致。")
        if (row.version != case.content_version
                or (row.content_hash and row.content_hash != case.content_hash)
                or row.status in {"archived", "deleted"}):
            raise ConflictError("内容已更改或撤回，本次审核仅适用于旧版本。")
        return row
    return None


def list_cases(
    db: Session,
    *,
    status: str | None = None,
    content_type: str | None = None,
    content_types: list[str] | None = None,
    assigned_reviewer_id: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[ModerationCase], int]:
    """列出审核案件。

    **过滤必须在服务端按授权范围完成**（设计书 §5.12）。

    `content_types` 是**多值**过滤（授权范围），`content_type` 是单值。
    两者都要在 SQL 里生效 —— 早前教师队列是「先分页、再在 Python 里按范围过滤」，
    于是范围外的案件把分页名额吃掉，教师只能看到当页里恰好在范围内的部分，
    更早的案件永远翻不到（§12 的 total 语义也一并错了）。
    """
    query = select(ModerationCase)
    if status:
        query = query.where(ModerationCase.status == status)
    if content_type:
        query = query.where(ModerationCase.content_type == content_type)
    if content_types is not None:
        query = query.where(ModerationCase.content_type.in_(content_types))
    if assigned_reviewer_id:
        query = query.where(ModerationCase.assigned_reviewer_id == assigned_reviewer_id)

    total = db.execute(
        select(func.count()).select_from(query.subquery())
    ).scalar_one()
    rows = (
        db.execute(query.order_by(ModerationCase.created_at.desc()).limit(limit).offset(offset))
        .scalars()
        .all()
    )
    return list(rows), int(total)
