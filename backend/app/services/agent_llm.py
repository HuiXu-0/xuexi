"""三个 Agent 的模型调用层。

对应设计书 §8.2 的三个 Agent：
- 搜索 A：意图解析（§4.4）
- 审核 B：语义风险分析（§5.6）
- 规划 C：计划草案生成（§6.6）

**三条不可让步的约束**（设计书 §8.1）：
1. **不编造**：模型只能基于平台真实条目给建议。提示词里明确约束，
   且结果里的资源引用**必须**由服务端用真实 ID 重新查一遍（§6.10 校验器）。
2. **失败要明说**：模型不可用时抛 `LlmError`，由调用方降级成
   `safe_fallback`，**绝不**返回「看起来正常的空结果」。
3. **事实与判断分离**（§8.2.2）：审核输出里 `evidence` 是可核查的事实，
   `reasoning` 是模型的主观解释，可以被推翻。

模型输出统一按 JSON 解析；解析失败按 `LlmError` 处理，不做「猜一个默认值」的兜底。
"""

from __future__ import annotations

import json
import re
from typing import Any

from sqlalchemy.orm import Session

from app.services import llm_service, prompt_service
from app.services.agent_run_log import (
    AGENT_MODERATION,
    AGENT_PLANNER,
    AGENT_SEARCH,
)

_JSON_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL)


def extract_json(text: str) -> dict[str, Any]:
    """从模型回复里提取 JSON 对象。

    模型有时会包 ```json 围栏，有时会前后带解释文字。
    这里做容错提取；实在提不出就抛错，让调用方降级。
    """
    raw = (text or "").strip()
    if not raw:
        raise llm_service.LlmError("模型返回了空内容")

    candidates = [raw]
    m = _JSON_FENCE.search(raw)
    if m:
        candidates.insert(0, m.group(1).strip())

    for cand in candidates:
        try:
            data = json.loads(cand)
            if isinstance(data, dict):
                return data
        except ValueError:
            continue
        # 退化：截取第一个 { 到最后一个 } 之间的内容
        start = cand.find("{")
        end = cand.rfind("}")
        if start != -1 and end > start:
            try:
                data = json.loads(cand[start : end + 1])
                if isinstance(data, dict):
                    return data
            except ValueError:
                continue

    raise llm_service.LlmError(f"模型输出无法解析为 JSON：{raw[:160]}")


# ── A. 搜索：意图解析 ─────────────────────────────────────────
def parse_intent(
    db: Session,
    query: str,
    *,
    request_id: str | None = None,
    trace_id: str | None = None,
    user_id: str | None = None,
) -> dict[str, Any]:
    """用模型解析搜索意图。

    返回 dict（字段与前端 `IntentResult` 对齐）。
    失败抛 `LlmError` —— 调用方应回退到规则解析，而不是报错。
    """
    system_prompt, prompt_version = prompt_service.get_active_prompt(db, "search")
    reply = llm_service.chat(
        db,
        system=system_prompt,
        prompt_version=prompt_version,
        user=f"用户查询：{query}",
        max_tokens=600,
        temperature=0.0,
        agent_name=AGENT_SEARCH,
        request_id=request_id,
        trace_id=trace_id,
        user_id=user_id,
    )
    data = extract_json(reply.text)

    # 兜底清洗：模型可能给出不受控的取值
    allowed_types = {
        "platform_note",
        "project_case",
        "external_resource",
        "competition",
        "official_notice",
        "learning_group",
        "forum_post",
    }
    allowed_diff = {"beginner", "intermediate", "advanced"}

    def _clean_list(value: Any, allowed: set[str] | None = None, limit: int = 8) -> list[str]:
        if not isinstance(value, list):
            return []
        out = []
        for item in value:
            if not isinstance(item, str):
                continue
            item = item.strip()
            if not item:
                continue
            if allowed is not None and item not in allowed:
                continue
            if item not in out:
                out.append(item)
            if len(out) >= limit:
                break
        return out

    return {
        "topics": _clean_list(data.get("topics"), limit=8),
        "resource_types": _clean_list(data.get("resource_types"), allowed=allowed_types),
        "difficulty": _clean_list(data.get("difficulty"), allowed=allowed_diff, limit=3),
        "expanded_terms": _clean_list(data.get("expanded_terms"), limit=8),
        "intent_type": (
            data.get("intent_type")
            if data.get("intent_type")
            in ("keyword_lookup", "learning_goal", "comparison", "other")
            else "keyword_lookup"
        ),
        "is_complex": bool(data.get("is_complex")),
        "clarification_needed": bool(data.get("clarification_needed")),
        "clarification_question": (
            str(data.get("clarification_question")).strip()
            if data.get("clarification_question")
            else None
        ),
    }


# ── B. 审核：语义风险分析 ─────────────────────────────────────
def analyze_content(
    db: Session,
    fields: dict[str, str],
    *,
    request_id: str | None = None,
    trace_id: str | None = None,
    user_id: str | None = None,
) -> dict[str, Any]:
    """语义风险分析。返回字段与 `moderation_service.analyze_case` 期望的一致。"""
    body = "\n\n".join(f"[{k}]\n{v}" for k, v in fields.items() if v)
    # 管理员当前启用的语义规则进入每次审核提示词；规则版本与正文同源，
    # 编辑或回滚后下一次审核立即使用数据库中的新版本。
    from app.services.moderation_rules import get_enabled_rules

    active_rules = [
        rule for rule in get_enabled_rules(db)
        if rule.rule_type == "semantic" and rule.body.strip()
    ]
    rules_text = "\n".join(
        f"- {rule.name}（范围：{rule.scope or '全部文字字段'}；级别：{rule.severity}）：{rule.body.strip()}"
        for rule in active_rules
    )
    system_prompt, prompt_version = prompt_service.get_active_prompt(db, "moderation")
    if rules_text:
        system_prompt += "\n\n当前平台启用的审核规则（必须逐条参考，引用原文证据）：\n" + rules_text
    reply = llm_service.chat(
        db,
        system=system_prompt,
        prompt_version=prompt_version,
        user=f"待审核内容：\n\n{body}",
        max_tokens=1200,
        temperature=0.0,
        agent_name=AGENT_MODERATION,
        request_id=request_id,
        trace_id=trace_id,
        user_id=user_id,
    )
    data = extract_json(reply.text)

    recommendation = data.get("recommendation")
    if recommendation not in ("allow", "review", "reject"):
        recommendation = "review"

    risk_level = data.get("risk_level")
    if risk_level not in ("low", "medium", "high"):
        risk_level = "medium"

    evidence = data.get("evidence")
    if not isinstance(evidence, list):
        evidence = []
    clean_evidence = []
    for item in evidence[:10]:
        if isinstance(item, dict) and isinstance(item.get("text_span"), str):
            clean_evidence.append(
                {
                    "text_span": item["text_span"][:200],
                    "rule_category": str(item.get("rule_category") or "其他")[:32],
                    "explanation": str(item.get("explanation") or "")[:300],
                }
            )

    categories = data.get("risk_categories")
    if not isinstance(categories, list):
        categories = []
    clean_categories = [str(c)[:32] for c in categories[:10] if isinstance(c, str)]

    uncertainty = data.get("uncertainty_reasons")
    if not isinstance(uncertainty, list):
        uncertainty = []

    return {
        "recommendation": recommendation,
        "risk_categories": clean_categories,
        "risk_level": risk_level,
        "evidence": clean_evidence,
        "uncertainty_reasons": [str(u)[:200] for u in uncertainty[:5] if isinstance(u, str)],
        "reasoning": str(data.get("reasoning") or "")[:1000],
        "prompt_version": prompt_version,
    }


# ── C. 规划：计划草案 ─────────────────────────────────────────
def generate_plan_draft(
    db: Session,
    *,
    goal_title: str,
    goal_description: str,
    weekly_minutes: int,
    max_weeks: int,
    skill_names: list[str],
    resource_ids: list[str],
    request_id: str | None = None,
    trace_id: str | None = None,
    user_id: str | None = None,
) -> dict[str, Any]:
    """生成计划草案（未落库，需用户确认后才保存）。

    返回的 stages 里的 resource_refs 会由调用方**重新校验**
    （只保留真实存在且用户有权访问的资源），模型说的不算数。
    """
    user = (
        f"学习目标：{goal_title}\n"
        f"目标说明：{goal_description or '（未填写）'}\n"
        f"每周可投入：{weekly_minutes} 分钟\n"
        f"最长周期：{max_weeks} 周\n"
        f"涉及技能：{'、'.join(skill_names) if skill_names else '（未指定）'}\n"
        f"可关联资源ID（只能用这些）：{', '.join(resource_ids) if resource_ids else '（无）'}"
    )
    system_prompt, prompt_version = prompt_service.get_active_prompt(db, "planner")
    reply = llm_service.chat(
        db,
        system=system_prompt,
        prompt_version=prompt_version,
        user=user,
        max_tokens=2000,
        temperature=0.2,
        agent_name=AGENT_PLANNER,
        request_id=request_id,
        trace_id=trace_id,
        user_id=user_id,
    )
    data = extract_json(reply.text)

    stages_raw = data.get("stages")
    if not isinstance(stages_raw, list) or not stages_raw:
        raise llm_service.LlmError("模型没有生成有效的阶段列表")

    stages = []
    for raw in stages_raw[:8]:
        if not isinstance(raw, dict):
            continue
        tasks_raw = raw.get("tasks")
        tasks = []
        if isinstance(tasks_raw, list):
            for t in tasks_raw[:10]:
                if isinstance(t, dict) and t.get("title"):
                    tasks.append(
                        {
                            "title": str(t["title"])[:120],
                            "detail": str(t.get("detail") or "")[:500],
                            "completion_criteria": str(t.get("completion_criteria") or "")[:300],
                        }
                    )
        if not tasks:
            continue
        refs = raw.get("resource_refs")
        if not isinstance(refs, list):
            refs = []
        stages.append(
            {
                "title": str(raw.get("title") or "未命名阶段")[:120],
                "objective": str(raw.get("objective") or "")[:400],
                "duration_weeks": int(raw.get("duration_weeks") or 1),
                "weekly_minutes": int(raw.get("weekly_minutes") or weekly_minutes),
                "tasks": tasks,
                "resource_refs": [str(r)[:64] for r in refs[:20] if isinstance(r, str)],
            }
        )

    if not stages:
        raise llm_service.LlmError("模型生成的阶段里没有有效任务")

    assumptions_raw = data.get("assumptions")
    assumptions = []
    if isinstance(assumptions_raw, list):
        for a in assumptions_raw[:10]:
            if isinstance(a, dict) and a.get("text"):
                assumptions.append(
                    {
                        "text": str(a["text"])[:300],
                        "based_on": str(a.get("based_on") or "模型推断")[:200],
                    }
                )
            elif isinstance(a, str) and a.strip():
                assumptions.append({"text": a.strip()[:300], "based_on": "模型推断"})

    risks_raw = data.get("risks")
    risks = [str(r)[:200] for r in (risks_raw or [])[:8] if isinstance(r, str)] if isinstance(risks_raw, list) else []

    return {"stages": stages, "assumptions": assumptions, "risks": risks}
