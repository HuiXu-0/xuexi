"""学习规划接口。

对应设计书 §6.12。
"""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.api.deps import CurrentUser, DbSession, RequiredUser
from app.core.config import get_settings
from app.core.envelope import AgentEnvelope, envelope
from app.core.errors import ConflictError
from app.models.learning import LearningActivity, LearningGoal, LearningPlan
from app.models.users import User
from app.services import agent_llm, llm_service
from app.services import learning_service as svc
from app.services.knowledge_service import concepts_for_skills

router = APIRouter(prefix="/api/learning", tags=["learning"])

# Agent 类接口单独挂到 /api/agents，与搜索 Agent 保持同一前缀约定
# （设计书 §8.2：三个 Agent 共用同一套 envelope 与调用约定）
agent_router = APIRouter(prefix="/api/agents", tags=["learning-agent"])
AGENT_KEY = "learning_planning_agent"


class ProfileUpdate(BaseModel):
    base_version: int | None = Field(default=None, ge=0)
    basics: dict[str, Any] = Field(default_factory=dict)
    preferences: dict[str, Any] = Field(default_factory=dict)
    display_name: str | None = Field(default=None, min_length=1, max_length=128)


GOAL_TYPES = (
    "course_learning",
    "skill_learning",
    "competition_preparation",
    "project_practice",
    "career_exploration",
)
PLAN_WEEK_OPTIONS = (4, 8, 12)


class GoalCreate(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    goal_type: str = "skill_learning"
    target_outcomes: list[str] = Field(default_factory=list)
    target_date: str | None = None
    weekly_available_minutes: int | None = None
    duration_weeks: int | None = Field(default=None, ge=1, le=52)
    current_level: str | None = None
    constraints: list[str] = Field(default_factory=list)


class EvidenceCreate(BaseModel):
    concept_id: str | None = None
    skill_id: str | None = None
    evidence_type: str = "UNKNOWN"
    capability_state: str = "unknown"
    source_id: str | None = None
    source_note: str | None = None


class PlanGenerateRequest(BaseModel):
    goal_id: str
    required_skill_ids: list[str] = Field(default_factory=list)
    weekly_available_minutes: int | None = None


class TaskStatusUpdate(BaseModel):
    status: str


class PlanAdjustRequest(BaseModel):
    base_version: int
    reason: str = ""
    draft: dict[str, Any] = Field(default_factory=dict)


@router.get("/profile")
def get_profile(ctx: RequiredUser, db: DbSession) -> dict[str, Any]:
    profile = svc.get_profile(db, ctx.user_id or "")
    user = db.get(User, ctx.user_id or "")
    if profile is None:
        return {
            "user_id": ctx.user_id,
            "display_name": user.display_name if user else "",
            "profile_version": 0,
            "basics": {},
            "preferences": {},
        }
    return {
        "user_id": profile.user_id,
        "display_name": user.display_name if user else "",
        "profile_version": profile.profile_version,
        "basics": json.loads(profile.basics or "{}"),
        "preferences": json.loads(profile.preferences or "{}"),
        "updated_at": profile.updated_at.isoformat(),
    }


@router.put("/profile")
def update_profile(
    payload: ProfileUpdate, ctx: RequiredUser, db: DbSession
) -> dict[str, Any]:
    # 先锁账号，首次创建画像时也能串行校验版本。
    user = db.get(User, ctx.user_id or "", with_for_update=True, populate_existing=True)
    if user is None:
        raise HTTPException(status_code=404, detail="账号不存在")
    if payload.display_name is not None:
        user.display_name = payload.display_name.strip()
        if not user.display_name:
            raise HTTPException(status_code=422, detail="显示名称不能为空")
    profile = svc.upsert_profile(
        db, ctx.user_id or "", payload.basics, payload.preferences, base_version=payload.base_version
    )
    return {
        "user_id": profile.user_id,
        "display_name": user.display_name,
        "profile_version": profile.profile_version,
        "basics": json.loads(profile.basics or "{}"),
        "preferences": json.loads(profile.preferences or "{}"),
    }


@router.get("/evidence")
def list_evidence(ctx: RequiredUser, db: DbSession) -> list[dict[str, Any]]:
    return [
        {
            "id": ev.id,
            "concept_id": ev.concept_id,
            "skill_id": ev.skill_id,
            "evidence_type": ev.evidence_type,
            "evidence_label": svc.EVIDENCE_TYPES.get(ev.evidence_type, ev.evidence_type),
            "capability_state": ev.capability_state,
            "state_label": svc.CAPABILITY_STATES.get(ev.capability_state, ev.capability_state),
            "source_note": ev.source_note,
            "observed_at": ev.observed_at.isoformat(),
        }
        for ev in svc.list_evidence(db, ctx.user_id or "")
    ]


@router.get("/activities")
def list_activities(ctx: RequiredUser, db: DbSession) -> list[dict[str, Any]]:
    """当前用户的任务状态活动记录；不把活动自动解释为能力掌握证据。"""
    from sqlalchemy import select

    rows = db.execute(
        select(LearningActivity)
        .where(LearningActivity.user_id == ctx.user_id)
        .order_by(LearningActivity.created_at.desc())
        .limit(100)
    ).scalars().all()
    return [
        {
            "id": row.id,
            "task_id": row.task_id,
            "activity_type": row.activity_type,
            "detail": json.loads(row.detail or "{}"),
            "created_at": row.created_at.isoformat() if row.created_at else None,
        }
        for row in rows
    ]


@router.post("/evidence", status_code=201)
def create_evidence(
    payload: EvidenceCreate, ctx: RequiredUser, db: DbSession
) -> dict[str, Any]:
    ev = svc.add_evidence(
        db,
        user_id=ctx.user_id or "",
        concept_id=payload.concept_id,
        skill_id=payload.skill_id,
        evidence_type=payload.evidence_type,
        capability_state=payload.capability_state,
        source_id=payload.source_id,
        source_note=payload.source_note,
    )
    return {"id": ev.id, "evidence_type": ev.evidence_type}


@router.post("/goals", status_code=201)
def create_goal(payload: GoalCreate, ctx: RequiredUser, db: DbSession) -> dict[str, Any]:
    import uuid
    from datetime import datetime

    goal = LearningGoal(
        id=f"goal_{uuid.uuid4().hex[:12]}",
        user_id=ctx.user_id or "",
        title=payload.title,
        goal_type=payload.goal_type,
        target_outcomes=json.dumps(payload.target_outcomes, ensure_ascii=False),
        target_date=(
            datetime.strptime(payload.target_date, "%Y-%m-%d").date()
            if payload.target_date
            else None
        ),
        weekly_available_minutes=payload.weekly_available_minutes,
        duration_weeks=payload.duration_weeks,
        current_level=payload.current_level,
        constraints=json.dumps(payload.constraints, ensure_ascii=False),
        status="active",
        created_at=datetime.now(),
    )
    db.add(goal)
    db.commit()
    db.refresh(goal)
    return {
        "id": goal.id,
        "title": goal.title,
        "goal_type": goal.goal_type,
        "target_outcomes": payload.target_outcomes,
        "weekly_available_minutes": goal.weekly_available_minutes,
        "duration_weeks": goal.duration_weeks,
    }


@router.get("/skills")
def list_skills(ctx: CurrentUser, db: DbSession) -> list[dict[str, Any]]:
    """列出平台知识本体中已定义的能力项（供学习规划页面选择）。"""
    from sqlalchemy import select

    from app.models.learning import Skill, SkillConceptRelation

    skills = db.execute(select(Skill).order_by(Skill.name)).scalars().all()
    rels = db.execute(select(SkillConceptRelation)).scalars().all()
    concepts_by_skill: dict[str, list[str]] = {}
    for r in rels:
        concepts_by_skill.setdefault(r.skill_id, []).append(r.concept_id)
    return [
        {
            "skill_id": s.id,
            "name": s.name,
            "description": s.description or "",
            "concept_ids": concepts_by_skill.get(s.id, []),
        }
        for s in skills
    ]


@router.get("/goals")
def list_goals(ctx: RequiredUser, db: DbSession) -> list[dict[str, Any]]:
    from sqlalchemy import select

    goals = db.execute(
        select(LearningGoal).where(LearningGoal.user_id == ctx.user_id)
    ).scalars().all()
    return [
        {
            "id": g.id,
            "title": g.title,
            "goal_type": g.goal_type,
            "target_outcomes": json.loads(g.target_outcomes or "[]"),
            "target_date": g.target_date.isoformat() if g.target_date else None,
            "weekly_available_minutes": g.weekly_available_minutes,
            "status": g.status,
        }
        for g in goals
    ]


@agent_router.post("/learning-plans/generate", response_model=AgentEnvelope)
def generate_plan(
    payload: PlanGenerateRequest, ctx: RequiredUser, db: DbSession
) -> AgentEnvelope:
    """生成计划草案。

    **只返回草案，不落库** —— 必须经用户确认（§6.9 的 present_plan_for_confirmation）。

    模型可用时由模型生成阶段与任务，但**服务端会重新校验一遍**
    （§6.10）：只保留真实可见的资源，知识点路径由服务端决定。
    模型不可用时退回规则版草案，并在 warnings 里说明。
    """
    from sqlalchemy import select

    from app.models.learning import Skill

    goal = db.get(LearningGoal, payload.goal_id)
    if goal is None or goal.user_id != ctx.user_id:
        raise HTTPException(status_code=404, detail="学习目标不存在")

    skill_ids = list(payload.required_skill_ids)
    inferred_skills = False
    needs_skill_selection = False
    if not skill_ids:
        all_skills = db.execute(select(Skill)).scalars().all()
        matched_skills = [
            s.id for s in all_skills if _skill_matches_title(s.name, goal.title)
        ]
        skill_ids = matched_skills
        if skill_ids:
            inferred_skills = True
        else:
            # 未匹配方向先让学生选，不再扩大到全部技能（批次 5 计划 §4.5）
            needs_skill_selection = True

    plan_concepts = concepts_for_skills(db, skill_ids)

    # 规则版草案：既是兜底，也是模型草案的校验基准
    fallback = svc.build_plan_draft(
        db,
        ctx,
        goal=goal,
        required_skill_ids=skill_ids,
        plan_concepts=plan_concepts,
        weekly_minutes=payload.weekly_available_minutes or goal.weekly_available_minutes,
    )

    warnings: list[str] = []
    if inferred_skills:
        warnings.append("未显式指定能力项，已按目标与平台知识本体匹配推荐能力路径。")
    if needs_skill_selection:
        warnings.append("未匹配到明确的学习方向，请先选择要学习的能力项。")
    draft = fallback
    generated_by = "rules"

    # ── 尝试用模型生成 ──
    try:
        skill_names = [svc._concept_name(db, cid) for cid in plan_concepts]
        # _match_resources 返回 (匹配到的资源列表, 缺失说明列表)
        matched_resources, _missing = svc._match_resources(
            db, ctx, fallback["coverage"]["to_learn_concepts"]
        )
        candidate_ids = [r["resource_id"] for r in matched_resources]
        raw = agent_llm.generate_plan_draft(
            db,
            goal_title=goal.title,
            goal_description=goal.goal_type,
            weekly_minutes=payload.weekly_available_minutes or goal.weekly_available_minutes or 360,
            max_weeks=12,
            skill_names=[n for n in skill_names if n],
            resource_ids=candidate_ids,
            user_id=ctx.user_id,
        )
        reconciled = svc.reconcile_llm_draft(db, ctx, raw, goal=goal, fallback=fallback)
        if reconciled.get("generated_by") == "llm":
            draft = reconciled
            generated_by = "llm"
    except llm_service.LlmError as exc:
        warnings.append(f"计划生成模型当前不可用，已改用规则版阶段划分（{exc}）。")

    problems = svc.validate_plan(db, ctx, draft, goal)

    status = "success"
    if problems:
        warnings.extend(problems)
        status = "partial"
    if any("不可用" in w for w in warnings):
        status = "partial"
    if draft["assumptions"]:
        warnings.append(
            "计划包含假设，用户修改后可只重算受影响阶段："
            + "、".join(a["text"] for a in draft["assumptions"])
        )

    return envelope(
        agent=AGENT_KEY,
        status=status,
        data={
            "draft": draft,
            "validation_errors": problems,
            "generated_by": generated_by,
            "needs_skill_selection": needs_skill_selection,
        },
        warnings=warnings,
    )


def _skill_matches_title(name: str | None, title: str | None) -> bool:
    """能力项名称与目标标题是否匹配：全名包含或共享 2 字连续片段。"""
    n = (name or "").lower().strip()
    t = (title or "").lower()
    if not n or not t:
        return False
    if n in t:
        return True
    nc, tc = n.replace(" ", ""), t.replace(" ", "")
    return any(nc[i : i + 2] in tc for i in range(len(nc) - 1))


def _validate_plan_goal_payload(payload: "GoalDraft") -> list[str]:
    problems: list[str] = []
    if not (payload.title or "").strip():
        problems.append("请填写学习目标。")
    if payload.goal_type not in GOAL_TYPES:
        problems.append("目标类型必须是：" + "、".join(GOAL_TYPES))
    if payload.duration_weeks not in PLAN_WEEK_OPTIONS:
        problems.append("周数只能选择 4、8 或 12 周。")
    if payload.weekly_available_minutes < 30 or payload.weekly_available_minutes > 10080:
        problems.append("每周可投入分钟数需在 30 到 10080 之间。")
    return problems


class GoalDraft(BaseModel):
    """试算/确认使用的目标输入（确认前不落正式目标）。"""

    title: str = Field(default="", max_length=255)
    goal_type: str = "skill_learning"
    duration_weeks: int = 8
    weekly_available_minutes: int = 300
    required_skill_ids: list[str] = Field(default_factory=list)
    material_refs: list[str] = Field(default_factory=list)
    current_level: str | None = None
    constraints: list[str] = Field(default_factory=list)


class PlanTrialRequest(GoalDraft):
    pass


def _check_material_refs(db: Session, ctx, refs: list[str]) -> tuple[list[str], list[str]]:
    from app.models.resources import Resource
    from app.services.permission_service import can_view_resource

    valid: list[str] = []
    problems: list[str] = []
    for rid in dict.fromkeys(r for r in refs if r):
        resource = db.get(Resource, rid)
        if resource is None:
            problems.append(f"引用的资料不存在：{rid}")
        elif not can_view_resource(ctx, resource):
            problems.append(f"引用的资料当前不可访问：{rid}")
        else:
            valid.append(rid)
    return valid, problems


def _build_trial(
    db: Session, ctx, payload: GoalDraft
) -> tuple[dict[str, Any], list[str], list[str], bool]:
    """生成试算草案（不落库）。规则生成与模型生成共用 validate_plan 校验。"""
    from sqlalchemy import select

    from app.models.learning import Skill

    problems = _validate_plan_goal_payload(payload)
    warnings: list[str] = []
    if problems:
        return {"stages": [], "assumptions": [], "coverage": {}}, problems, warnings, False

    skill_ids = list(payload.required_skill_ids)
    needs_selection = False
    if not skill_ids:
        all_skills = db.execute(select(Skill)).scalars().all()
        skill_ids = [s.id for s in all_skills if _skill_matches_title(s.name, payload.title)]
        if not skill_ids:
            needs_selection = True
            warnings.append("未匹配到明确的学习方向，请先选择要学习的能力项。")

    valid_refs, ref_problems = _check_material_refs(db, ctx, payload.material_refs)
    problems.extend(ref_problems)

    goal = LearningGoal(
        id="trial",
        user_id=ctx.user_id or "",
        title=payload.title.strip(),
        goal_type=payload.goal_type,
        target_outcomes="[]",
        weekly_available_minutes=payload.weekly_available_minutes,
        duration_weeks=payload.duration_weeks,
        current_level=payload.current_level,
        constraints=json.dumps(payload.constraints, ensure_ascii=False),
        status="active",
        created_at=__import__("datetime").datetime.now(),
    )
    plan_concepts = concepts_for_skills(db, skill_ids)
    draft = svc.build_plan_draft(
        db,
        ctx,
        goal=goal,
        required_skill_ids=skill_ids,
        plan_concepts=plan_concepts,
        weekly_minutes=payload.weekly_available_minutes,
    )
    draft["goal_title"] = payload.title.strip()
    draft["goal_type"] = payload.goal_type
    draft["duration_weeks"] = payload.duration_weeks
    draft["weekly_available_minutes"] = payload.weekly_available_minutes
    draft["material_refs"] = valid_refs
    # 关联资源标题（批量查询；供试算草案直接显示标题而不是内部编号）
    from app.models.resources import Resource as _Resource

    draft_rids = {
        rid
        for stage in draft.get("stages") or []
        for task in stage.get("tasks") or []
        for rid in (task.get("resource_ids") or [])
    }
    if draft_rids:
        titles = {
            row.id: row.title
            for row in db.execute(
                select(_Resource.id, _Resource.title).where(_Resource.id.in_(draft_rids))
            ).all()
        }
        draft["resource_titles"] = {rid: titles.get(rid, "资料暂不可用") for rid in draft_rids}
    if valid_refs and draft.get("stages"):
        # 带入的材料引用进入第一阶段的资源清单（去重）
        tasks = draft["stages"][0].get("tasks") or []
        if tasks:
            tasks[0]["resource_ids"] = list(
                dict.fromkeys(list(tasks[0].get("resource_ids") or []) + valid_refs)
            )
    if problems:
        return draft, problems, warnings, needs_selection
    problems = svc.validate_plan(db, ctx, draft, goal)
    return draft, problems, warnings, needs_selection


def _budget_payload(payload: GoalDraft, draft: dict[str, Any]) -> dict[str, Any]:
    planned = 0
    for stage in draft.get("stages") or []:
        for task in stage.get("tasks") or []:
            try:
                planned += int(task.get("estimated_minutes") or 0)
            except (TypeError, ValueError):
                pass
    budget_minutes = int(payload.duration_weeks) * int(payload.weekly_available_minutes)
    return {
        "duration_weeks": payload.duration_weeks,
        "weekly_available_minutes": payload.weekly_available_minutes,
        "budget_minutes": budget_minutes,
        "planned_minutes": planned,
        "over_budget": planned > budget_minutes,
    }


@router.post("/plans/trial")
def trial_plan(
    payload: PlanTrialRequest, ctx: RequiredUser, db: DbSession
) -> dict[str, Any]:
    """学习计划试算：只返回草案与预算校验，**不创建目标、不落库**。"""
    if not get_settings().feature_planner_generation:
        raise HTTPException(status_code=403, detail="学习规划生成功能当前未开启。")
    draft, problems, warnings, needs_selection = _build_trial(db, ctx, payload)
    return {
        "draft": draft,
        "validation_errors": problems,
        "warnings": warnings,
        "needs_skill_selection": needs_selection,
        "budget": _budget_payload(payload, draft),
        "generated_by": "rules",
    }


class PlanConfirmRequest(BaseModel):
    """确认保存计划。

    草案由前端回传，但**服务端会重新校验一遍** ——
    不信任前端传来的内容（设计书 §9.1 同一原则）。
    两种用法：
    - 旧流程：传 `goal_id`（目标此前已由 `/goals` 创建）；
    - 新流程：传 `goal`（首批试算后确认），一次创建目标、计划、阶段和任务；
      `request_id` 用于幂等去重，重复确认只落一份计划，失败全部回滚。
    """

    goal_id: str | None = None
    goal: GoalDraft | None = None
    draft: dict[str, Any] = Field(default_factory=dict)
    request_id: str | None = Field(default=None, max_length=64)


@router.post("/plans/confirm", status_code=201)
def confirm_plan(
    payload: PlanConfirmRequest, ctx: RequiredUser, db: DbSession
) -> dict[str, Any]:
    """确认并保存草案（目标 + 计划 + 阶段 + 任务同一事务；支持请求标识幂等）。"""
    import uuid as _uuid
    from datetime import datetime as _dt

    from sqlalchemy import select as _select

    from app.models.learning import PlanConfirmRequest as _ConfirmLog

    if not get_settings().feature_planner_generation:
        raise HTTPException(status_code=403, detail="学习规划生成功能当前未开启。")

    request_id = (payload.request_id or "").strip() or None
    if request_id:
        existing = db.get(_ConfirmLog, request_id)
        if existing is not None:
            if existing.user_id != ctx.user_id:
                raise HTTPException(status_code=409, detail="请求标识冲突，请重新提交。")
            plan = db.get(LearningPlan, existing.plan_id)
            if plan is not None:
                return {
                    "plan_id": plan.id,
                    "goal_id": plan.goal_id,
                    "version": plan.version,
                    "status": plan.status,
                    "deduplicated": True,
                }

    created_goal = False
    try:
        if payload.goal_id:
            goal = db.get(LearningGoal, payload.goal_id)
            if goal is None or goal.user_id != ctx.user_id:
                raise HTTPException(status_code=404, detail="学习目标不存在")
        elif payload.goal is not None:
            goal_problems = _validate_plan_goal_payload(payload.goal)
            if goal_problems:
                raise HTTPException(
                    status_code=422, detail={"validation_errors": goal_problems}
                )
            refs, ref_problems = _check_material_refs(db, ctx, payload.goal.material_refs)
            if ref_problems:
                raise HTTPException(
                    status_code=422, detail={"validation_errors": ref_problems}
                )
            goal = LearningGoal(
                id=f"goal_{_uuid.uuid4().hex[:12]}",
                user_id=ctx.user_id or "",
                title=payload.goal.title.strip(),
                goal_type=payload.goal.goal_type,
                target_outcomes="[]",
                weekly_available_minutes=payload.goal.weekly_available_minutes,
                duration_weeks=payload.goal.duration_weeks,
                current_level=payload.goal.current_level,
                constraints=json.dumps(payload.goal.constraints, ensure_ascii=False),
                status="active",
                created_at=_dt.now(),
            )
            db.add(goal)
            db.flush()
            created_goal = True
            # 回读校验：材料引用必须仍然可访问，且草案预算不得超过周预算
            draft = dict(payload.draft or {})
            draft["material_refs"] = refs
        else:
            raise HTTPException(status_code=422, detail={"validation_errors": ["缺少学习目标。"]})

        problems = svc.validate_plan(db, ctx, payload.draft, goal)
        if problems:
            db.rollback()
            raise HTTPException(status_code=422, detail={"validation_errors": problems})

        plan = svc.persist_plan(db, ctx, goal=goal, draft=payload.draft, commit=False)
        if payload.request_id:
            db.add(
                _ConfirmLog(
                    request_id=request_id,
                    user_id=ctx.user_id or "",
                    plan_id=plan.id,
                    created_at=_dt.now(),
                )
            )
        db.commit()
        db.refresh(plan)
    except HTTPException:
        if created_goal or db.new:
            db.rollback()
        raise
    except Exception:
        db.rollback()
        raise

    return {
        "plan_id": plan.id,
        "goal_id": plan.goal_id,
        "version": plan.version,
        "status": plan.status,
        "goal_title": goal.title,
        "duration_weeks": goal.duration_weeks,
        "weekly_available_minutes": goal.weekly_available_minutes,
    }


def _task_resource_items(db: Session, task) -> list[dict[str, Any]]:
    """批量返回任务引用资源的可展示标题与类型；缺失给「资料暂不可用」。"""
    from sqlalchemy import select as _select

    from app.models.resources import Resource as _Resource

    ids = [rt.resource_id for rt in task.resources]
    if not ids:
        return []
    rows = db.execute(
        _select(_Resource.id, _Resource.title, _Resource.resource_type).where(
            _Resource.id.in_(ids)
        )
    ).all()
    by_id = {row.id: row for row in rows}
    out = []
    for rid in ids:
        row = by_id.get(rid)
        out.append(
            {
                "resource_id": rid,
                "title": row.title if row is not None else "资料暂不可用",
                "resource_type": row.resource_type if row is not None else "",
            }
        )
    return out


def _serialize_plan(db: Session, plan: LearningPlan) -> dict[str, Any]:
    """序列化学习计划详情，供列表接口与单条详情接口共用。"""
    from sqlalchemy import select

    from app.models.learning import LearningTask, PlanStage

    stages = db.execute(
        select(PlanStage).where(PlanStage.plan_id == plan.id).order_by(PlanStage.sequence)
    ).scalars().all()

    stage_payload = []
    for stage in stages:
        tasks = db.execute(
            select(LearningTask).where(LearningTask.stage_id == stage.id)
        ).scalars().all()
        stage_payload.append(
            {
                "stage_id": stage.id,
                "sequence": stage.sequence,
                "title": stage.title,
                "objective": stage.objective,
                "success_criteria": json.loads(stage.success_criteria or "[]"),
                "tasks": [
                    {
                        "task_id": t.id,
                        "title": t.title,
                        "estimated_minutes": t.estimated_minutes,
                        "status": t.status,
                        "completion_criteria": json.loads(t.completion_criteria or "[]"),
                        "resource_ids": [rt.resource_id for rt in t.resources],
                        "resource_items": _task_resource_items(db, t),
                        "concept_ids": [link.concept_id for link in t.concepts],
                        "skill_ids": sorted(link.skill_id for link in t.skills),
                    }
                    for t in tasks
                ],
            }
        )

    goal = db.get(LearningGoal, plan.goal_id) if plan.goal_id else None
    return {
        "plan_id": plan.id,
        "goal_id": plan.goal_id,
        "goal_title": goal.title if goal else "",
        "goal_type": goal.goal_type if goal else "",
        "duration_weeks": goal.duration_weeks if goal else None,
        "weekly_available_minutes": goal.weekly_available_minutes if goal else None,
        "version": plan.version,
        "status": plan.status,
        "lock_version": plan.lock_version,
        "assumptions": json.loads(plan.assumptions or "[]"),
        "stages": stage_payload,
        "created_at": plan.created_at.isoformat() if plan.created_at else None,
    }


@router.get("/plans")
def list_plans(
    ctx: RequiredUser, db: DbSession, status: str | None = None
) -> dict[str, Any]:
    """列出当前用户的学习计划。"""
    from sqlalchemy import select

    query = select(LearningPlan).where(LearningPlan.user_id == ctx.user_id)
    if status:
        query = query.where(LearningPlan.status == status)
    plans = (
        db.execute(query.order_by(LearningPlan.created_at.desc()).limit(20))
        .scalars()
        .all()
    )
    items = [_serialize_plan(db, p) for p in plans]
    return {"total": len(items), "items": items}


@router.get("/plans/{plan_id}")
def get_plan(plan_id: str, ctx: RequiredUser, db: DbSession) -> dict[str, Any]:
    """查看计划详情。"""
    plan = db.get(LearningPlan, plan_id)
    if plan is None or plan.user_id != ctx.user_id:
        raise HTTPException(status_code=404, detail="学习计划不存在")
    return _serialize_plan(db, plan)


@router.post("/tasks/{task_id}/status")
def update_task(
    task_id: str, payload: TaskStatusUpdate, ctx: RequiredUser, db: DbSession
) -> dict[str, Any]:
    """更新任务状态。

    **状态流转要校验前置状态**（设计书 §10.6.2）：
    从 pending 不能直接跳到 completed。
    """
    try:
        task = svc.update_task_status(
            db, ctx, task_id=task_id, new_status=payload.status
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"task_id": task.id, "status": task.status}


@router.post("/plans/{plan_id}/adjust")
def adjust_plan(
    plan_id: str, payload: PlanAdjustRequest, ctx: RequiredUser, db: DbSession
) -> dict[str, Any]:
    """调整计划 → 创建新版本。

    **乐观锁**：base_version 不匹配返回 409，不静默覆盖（设计书 §10.6.1）。
    """
    try:
        new_plan = svc.adjust_plan(
            db,
            ctx,
            plan_id=plan_id,
            base_version=payload.base_version,
            new_draft=payload.draft,
            adjustment_reason=payload.reason,
        )
    except ConflictError as exc:
        raise HTTPException(status_code=409, detail=exc.to_dict()["error"]) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {
        "plan_id": new_plan.id,
        "version": new_plan.version,
        "status": new_plan.status,
    }
