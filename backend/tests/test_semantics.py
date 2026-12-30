"""语义断言：验证「结果本身对不对」，而不是「接口没报错」。

## 为什么要有这个文件

2026-11 那批测试（20 个）断言的全是 status code 和字段名，
所以它们**不可能**抓到后来被实际使用发现的 5 个语义缺陷：

    B1 计划落库用草案局部 ID 当主键 → 存第二份就撞 PRIMARY KEY
    B2 chat() 收了 max_tokens 但 helper 写死 1024
    B3 阶段周时长当每个任务的分钟数 → 总时长虚增
    B4 _active_model_name() 开 SessionLocal 不关
    B5 MATCH...AGAINST 没有 WHERE → 返回不相关的行

本文件的断言**断言结果的内容**：搜出来的每条是不是真的含查询词、
计划能不能连存两份、任务时长加起来是不是在预算内。

## xfail(strict=True) 的用法

当前有缺陷的断言用 `xfail(strict=True, reason=...)` 标记：
- 现在跑 → 报 **xfailed**，说明这条断言确实抓到了那个缺陷
- 缺陷被修好 → 报 **XPASS(strict) 并让整个测试失败**，
  强制有人把标记摘掉 —— 避免"修好了但标记还在，缺陷静默回归"

strict=True 是刻意的：宁可让 CI 报红，也不让标记烂在那里不管。
"""

from __future__ import annotations

import uuid
from datetime import datetime

import pytest
from sqlalchemy import select

from app.models.learning import (
    LearningGoal,
    LearningPlan,
    LearningTask,
    LearningTaskSkill,
    PlanStage,
    Skill,
    SkillConceptRelation,
    KnowledgeConcept,
)
from app.models.moderation import ModerationCase
from app.models.resources import Resource
from app.models.users import ScopeGrant, UserCapability, User


# ─────────────────────────────────────────────────────────────
# 工具
# ─────────────────────────────────────────────────────────────
def _seed_knowledge(db) -> list[str]:
    """写入最小知识领域（概念 + 能力 + 映射）。

    规则版计划草案是**按知识点切分阶段**的 ——
    没有知识点，草案的 stages 就是空的，后面几条断言会假失败。
    """
    concepts = []
    for i, name in enumerate(["线性代数基础", "矩阵运算", "特征值与特征向量"], start=1):
        cid = f"kc_probe_{i}"
        db.add(
            KnowledgeConcept(
                id=cid,
                canonical_name=name,
                description=f"{name}相关知识",
                difficulty="beginner",
                status="active",
            )
        )
        concepts.append(cid)
    db.flush()

    skills = []
    for i, (sid, sname, cid) in enumerate(
        [
            ("sk_probe_1", "线性代数能力", concepts[0]),
            ("sk_probe_2", "矩阵运算能力", concepts[1]),
            ("sk_probe_3", "特征值分析能力", concepts[2]),
        ],
        start=1,
    ):
        db.add(Skill(id=sid, name=sname, description=f"{sname}能力"))
        db.add(
            SkillConceptRelation(
                id=f"scr_probe_{i}",
                skill_id=sid,
                concept_id=cid,
                confidence_label="reviewed",
                source_type="teacher",
            )
        )
        skills.append(sid)
    db.commit()
    return skills


def _make_resource(db, title: str, summary: str, *, status: str = "published",
                   visibility: str = "campus", author: str = "u_student") -> str:
    """直接插一条资源（含 ngram 全文索引列 ft_search_text）。"""
    rid = f"res_{uuid.uuid4().hex[:12]}"
    db.add(
        Resource(
            id=rid,
            resource_type="platform_note",
            title=title,
            summary=summary,
            status=status,
            visibility=visibility,
            license_code="all_rights_reserved",
            source_type="student",
            author_id=author,
            created_by=author,
            version=1,
            ft_search_text=f"{title} {summary}",
            created_at=datetime.now(),
            updated_at=datetime.now(),
        )
    )
    db.commit()
    return rid


def _login(client, seeded, role: str) -> dict:
    r = client.post(
        "/api/auth/login",
        json={"account": role, "password": seeded["password"]},
    )
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


# ═════════════════════════════════════════════════════════════
# ① 搜索：结果必须真的含查询词（钉住 B5）
# ═════════════════════════════════════════════════════════════
def test_search_results_actually_contain_the_query_term(client, db, seeded):
    """搜「线性代数」，返回的每一条都必须真的含这个词。

    B5 缺陷：MATCH...AGAINST 只放在 SELECT 里当分数、没有 WHERE，
    于是返回的是「前 N 行」而不是「匹配的行」——
    实测 22 条资源里只有 1 条含「线性代数」，却返回 20 条。
    """
    hit = _make_resource(db, "数学基础学习入口", "按线性代数、概率论整理")
    _make_resource(db, "Python 入门", "基础语法与标准库")
    _make_resource(db, "从零学硬件", "嵌入式与传感器")

    r = client.post(
        "/api/agents/search",
        headers=_login(client, seeded, "student"),
        json={"query": "线性代数", "mode": "fast"},
    )
    assert r.status_code == 200
    items = r.json()["data"]["groups"]
    ids = [it["resource_id"] for g in items for it in g["items"]]

    assert hit in ids, "真正命中的资源没返回"
    for rid in ids:
        row = db.get(Resource, rid)
        haystack = f"{row.title} {row.summary} {row.ft_search_text or ''}"
        assert "线性代数" in haystack, (
            f"返回了与查询无关的资源：{row.title!r}（id={rid}）"
        )


def test_unrelated_query_returns_nothing(client, db, seeded):
    """完全无关的查询不该返回任何东西。"""
    _make_resource(db, "数学基础学习入口", "按线性代数、概率论整理")
    _make_resource(db, "Python 入门", "基础语法与标准库")

    r = client.post(
        "/api/agents/search",
        headers=_login(client, seeded, "student"),
        json={"query": "量子色动力学", "mode": "fast"},
    )
    assert r.status_code == 200
    total = r.json()["data"]["total"]
    assert total == 0, f"无关查询却返回了 {total} 条"


# ═════════════════════════════════════════════════════════════
# ② 计划：能连存两份不撞主键（钉住 B1）
# ═════════════════════════════════════════════════════════════
def _make_goal_and_draft(client, db, seeded, title: str) -> tuple[str, dict]:
    h = _login(client, seeded, "student")
    g = client.post(
        "/api/learning/goals",
        headers=h,
        json={"title": title, "goal_type": "skill_learning", "weekly_available_minutes": 360},
    )
    gid = g.json()["id"]
    r = client.post(
        "/api/agents/learning-plans/generate",
        headers=h,
        json={
            "goal_id": gid,
            # 未匹配方向时不再扩大到全部技能（批次 5）：测试显式给出目标能力项
            "required_skill_ids": ["sk_probe_1", "sk_probe_2", "sk_probe_3"],
            "weekly_available_minutes": 360,
        },
    )
    assert r.status_code == 200, r.text
    return gid, r.json()["data"]["draft"]

def test_can_persist_two_plans_without_primary_key_conflict(client, db, seeded):
    """同一用户连续保存两份计划，不得撞 PRIMARY KEY。

    B1 缺陷：草案用 stage_01 / task_01_01 这类局部 ID，
    落库时直接当主键用 → 存第二份必然冲突。
    """
    _seed_knowledge(db)
    h = _login(client, seeded, "student")

    gid1, draft1 = _make_goal_and_draft(client, db, seeded, "计划一")
    r1 = client.post(
        "/api/learning/plans/confirm",
        headers=h,
        json={"goal_id": gid1, "draft": draft1},
    )
    assert r1.status_code in (200, 201), f"第一份计划保存失败：{r1.text}"

    gid2, draft2 = _make_goal_and_draft(client, db, seeded, "计划二")
    r2 = client.post(
        "/api/learning/plans/confirm",
        headers=h,
        json={"goal_id": gid2, "draft": draft2},
    )
    assert r2.status_code in (200, 201), (
        f"第二份计划保存失败（主键冲突）：{r2.status_code} {r2.text[:300]}"
    )
    assert r1.json()["plan_id"] != r2.json()["plan_id"]


# ═════════════════════════════════════════════════════════════
# ③ 计划：任务时长总和不得超过阶段预算（钉住 B3）
# ═════════════════════════════════════════════════════════════
def test_task_minutes_total_stays_within_stage_budget(client, db, seeded):
    """每个任务估时之和，不得超过「每周预算 × 7 天 × 阶段数」。

    B3 缺陷：把阶段的每周分钟数直接当**每个任务**的分钟数，
    于是总时长 = 周时长 × 任务数，凭空翻好几倍。
    """
    _seed_knowledge(db)
    h = _login(client, seeded, "student")
    gid, draft = _make_goal_and_draft(client, db, seeded, "时长校验")

    weekly = 360
    total_tasks = 0
    total_minutes = 0
    for stage in draft.get("stages", []):
        for task in stage.get("tasks", []):
            total_tasks += 1
            total_minutes += int(task.get("estimated_minutes") or 0)

    if total_tasks:
        budget = weekly * 7 * max(1, len(draft.get("stages", [])))
        assert total_minutes <= budget, (
            f"任务总时长 {total_minutes} 分钟超出预算 {budget} 分钟"
            f"（{total_tasks} 个任务）"
        )


# ═════════════════════════════════════════════════════════════
# ④ LLM：请求体必须带着调用方传的 max_tokens（钉住 B2）
# ═════════════════════════════════════════════════════════════
def test_llm_chat_sends_callers_max_tokens(db, monkeypatch):
    """chat(max_tokens=N) 发出去的请求体里必须是 N。

    B2 缺陷：chat() 收了 max_tokens，helper 里却写死 1024 —— 参数形同虚设。
    """
    from app.models.llm_providers import LlmProvider
    from app.services import llm_service

    captured: dict = {}

    class FakeResp:
        status_code = 200

        @staticmethod
        def json():
            return {
                "model": "m",
                "content": [{"type": "text", "text": "ok"}],
                "usage": {},
            }

    def fake_post(url, headers=None, json=None, **kw):
        captured["body"] = json
        captured["url"] = url
        return FakeResp()

    class FakeClient:
        def __init__(self, **kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def post(self, url, headers=None, json=None, **kw):
            captured["body"] = json
            captured["url"] = url
            return FakeResp()

    monkeypatch.setattr(llm_service.httpx, "Client", FakeClient)

    provider = LlmProvider(
        id="llmp_probe",
        code="probe",
        name="探针",
        protocol="anthropic",
        base_url="https://example.invalid/anthropic",
        api_key_enc=llm_service.encrypt_key("sk-test"),
        default_model="m",
        enabled=True,
        is_active=False,
        sort_order=999,
    )
    db.add(provider)
    db.commit()

    llm_service.chat(db, system="s", user="u", max_tokens=321, provider=provider)
    assert captured.get("body", {}).get("max_tokens") == 321, (
        f"请求体里的 max_tokens 是 {captured.get('body', {}).get('max_tokens')}，"
        f"调用方传的是 321"
    )


# ═════════════════════════════════════════════════════════════
# ⑤ 权限矩阵：四种身份 × 关键接口（钉住「读路径不看 status」等）
# ═════════════════════════════════════════════════════════════
def test_draft_resource_is_invisible_to_other_users(client, db, seeded):
    """未审核的草稿，除了作者谁都不该看见 —— 列表和详情都不行。

    现状缺陷：读路径只判 visibility、从不判 status →
    学生 B 能在列表里看到学生 A 的草稿，也能按 ID 读到正文。
    """
    rid = _make_resource(
        db, "未审核草稿", "这条还没过审", status="draft", author="u_teacher"
    )
    h = _login(client, seeded, "student")

    r = client.get("/api/resources", headers=h)
    assert r.status_code == 200
    listed = [i["resource_id"] for i in r.json()["items"]]
    assert rid not in listed, "别人的未审核草稿出现在了列表里"

    r2 = client.get(f"/api/resources/{rid}", headers=h)
    assert r2.status_code == 404, (
        f"按 ID 读到了别人的未审核草稿：HTTP {r2.status_code}"
    )


def test_removed_resource_is_not_readable(client, db, seeded):
    """被审核拒绝（status=removed）的内容不该还能被读到。"""
    rid = _make_resource(
        db, "已拒绝内容", "垃圾广告", status="removed", author="u_teacher"
    )
    r = client.get(f"/api/resources/{rid}", headers=_login(client, seeded, "student"))
    assert r.status_code == 404, f"已拒绝的内容仍可读：HTTP {r.status_code}"


def test_guest_cannot_submit_moderation_check(client, db, seeded):
    """未登录不该能提交审核。"""
    r = client.post(
        "/api/moderation/check",
        json={"content_type": "platform_note", "content_id": "x",
              "snapshot": {"title": "访客提交"}},
    )
    assert r.status_code in (401, 403), f"访客提交审核被接受：HTTP {r.status_code}"


def test_submitter_id_cannot_be_spoofed(client, db, seeded):
    """学生提交的案件，归属必须是学生自己，不能冒名。"""
    # 用**真实存在且属于该学生**的资源 ——
    # 早前这里写 content_id="x"，新的归属校验会正确返回 404，测不到冒名逻辑。
    rid = _make_resource(db, "冒名测试", "内容", status="draft", author="u_student")
    r = client.post(
        "/api/moderation/check",
        headers=_login(client, seeded, "student"),
        json={"content_type": "platform_note", "content_id": rid,
              "submitter_id": "u_teacher", "snapshot": {"title": "冒名"}},
    )
    assert r.status_code in (200, 201)
    case = db.execute(
        select(ModerationCase).where(ModerationCase.id == r.json()["data"]["case_id"])
    ).scalar_one_or_none()
    assert case is not None and case.submitter_id == "u_student", (
        f"案件归属被伪造成了 {case.submitter_id if case else '?'}"
    )


def test_restricted_user_cannot_create_resources(client, db, seeded):
    """被限制发布的用户不该还能创建内容。"""
    admin_h = _login(client, seeded, "admin")
    client.post(
        f"/api/admin/accounts/{seeded['accounts']['student']}/action",
        headers=admin_h,
        json={"action": "restrict", "scope": "restrict_publish", "reason": "测试"},
    )
    r = client.post(
        "/api/resources",
        headers=_login(client, seeded, "student"),
        json={"resource_type": "platform_note", "title": "受限用户发布", "summary": "x"},
    )
    assert r.status_code in (401, 403), (
        f"被限制发布的用户仍然创建成功：HTTP {r.status_code}"
    )


def test_reviewer_with_empty_scope_cannot_act_out_of_scope(client, db, seeded):
    """作用域为空的审核人，不该能处置范围外的案件。"""
    sg_id = f"sg_probe_{uuid.uuid4().hex[:6]}"
    db.add(ScopeGrant(id=sg_id, label="空范围", resource_types=""))
    db.commit()

    admin_h = _login(client, seeded, "admin")
    client.post(
        f"/api/admin/accounts/{seeded['accounts']['teacher']}/action",
        headers=admin_h,
        json={"action": "assign", "capability": "reviewer",
              "scope_grant_id": sg_id, "reason": "测试"},
    )
    db.commit()

    # competition 不在默认范围内
    rid = _make_resource(db, "竞赛条目", "某个比赛", status="published")
    db.get(Resource, rid).resource_type = "competition"
    db.commit()
    r = client.post(
        "/api/moderation/check",
        headers=admin_h,
        json={"content_type": "competition", "content_id": rid,
              "snapshot": {"title": "竞赛"}},
    )
    case_id = r.json()["data"]["case_id"]

    r2 = client.post(
        f"/api/moderation/cases/{case_id}/review",
        headers=_login(client, seeded, "teacher"),
        json={"action": "approve", "reason": "越权尝试"},
    )
    assert r2.status_code in (401, 403), (
        f"空作用域的审核人处置了范围外案件：HTTP {r2.status_code}"
    )


# ═════════════════════════════════════════════════════════════
# ⑥ 审核结论与状态流转
# ═════════════════════════════════════════════════════════════
def test_model_reject_is_reported_as_pending_review_not_success(
    client, db, seeded, monkeypatch
):
    """模型判 reject → envelope status 是 pending_review，不是 success、也不是 failed。

    设计书 §5.7：「自动拒绝只允许用于经过平台确认、可解释、可测试的硬规则。
    其余模型判断默认 REVIEW。」所以模型说「这是垃圾广告」并不等于内容被拒 ——
    它进的是人工复核队列，envelope 相应地报 pending_review。

    设计书 §8.2.1：failed=内容有问题，safe_fallback=服务挂了，
    混成同一个提示就是在跟用户说错话。pending_review 是第三件事 —— 内容待人工看。
    """
    from app.api.v1 import moderation as mod_api

    monkeypatch.setattr(
        mod_api.agent_llm, "analyze_content",
        lambda db, fields, **kwargs: {
            "recommendation": "reject",
            "risk_categories": ["垃圾广告"],
            "risk_level": "high",
            "evidence": [{"text_span": fields.get("title", "")[:20],
                          "rule_category": "垃圾广告", "explanation": "测试"}],
            "uncertainty_reasons": [],
            "reasoning": "测试",
        },
    )

    rid = _make_resource(db, "垃圾广告内容", "加微信", status="draft", author="u_student")
    r = client.post(
        "/api/moderation/check",
        headers=_login(client, seeded, "student"),
        json={"content_type": "platform_note", "content_id": rid,
              "snapshot": {"title": "垃圾广告内容", "body": "加微信"}},
    )
    assert r.json()["data"]["decision"] == "REVIEW", (
        f"模型判断不该自动终结，应转人工复核：{r.json()["data"]["decision"]}"
    )
    assert r.json()["status"] == "pending_review", (
        f"模型判断的 envelope 应为 pending_review，实际 {r.json()["status"]}"
    )


def test_reject_advances_case_status(client, db, seeded, monkeypatch):
    """被拒的案件状态必须离开 analyzing，否则教师队列里永远显示待处理。"""
    from app.api.v1 import moderation as mod_api

    monkeypatch.setattr(
        mod_api.agent_llm, "analyze_content",
        lambda db, fields, **kwargs: {
            "recommendation": "reject", "risk_categories": ["垃圾广告"],
            "risk_level": "high",
            # 必须有可定位的证据，否则 _is_explainable 为假 → 走 REVIEW 分支，
            # 那条断言会"空洞通过"（测不出 REJECT 路径的问题）。
            "evidence": [{"text_span": fields.get("title", "")[:20],
                          "rule_category": "垃圾广告", "explanation": "测试"}],
            "uncertainty_reasons": [], "reasoning": "测试",
        },
    )

    # 用**真实存在且属于该学生**的资源 ——
    # 早前这里写 content_id="x"，新的归属校验会正确返回 404，测不到冒名逻辑。
    rid = _make_resource(db, "垃圾广告", "加微信", status="draft", author="u_student")
    r = client.post(
        "/api/moderation/check",
        headers=_login(client, seeded, "student"),
        json={"content_type": "platform_note", "content_id": rid,
              "snapshot": {"title": "垃圾广告", "body": "加微信"}},
    )
    case_id = r.json()["data"]["case_id"]
    db.expire_all()
    case = db.execute(
        select(ModerationCase).where(ModerationCase.id == case_id)
    ).scalar_one_or_none()
    assert case is not None and case.status != "analyzing", (
        f"被拒后案件状态仍是 {case.status if case else '?'}"
    )


def test_lock_version_increments_on_adjust(client, db, seeded):
    """调整计划后 lock_version 必须递增，否则乐观锁形同虚设。"""
    _seed_knowledge(db)
    h = _login(client, seeded, "student")
    gid, draft = _make_goal_and_draft(client, db, seeded, "乐观锁")

    r = client.post(
        "/api/learning/plans/confirm",
        headers=h,
        json={"goal_id": gid, "draft": draft},
    )
    assert r.status_code in (200, 201)
    plan_id = r.json()["plan_id"]

    db.expire_all()
    before = db.execute(
        select(LearningPlan).where(LearningPlan.id == plan_id)
    ).scalar_one_or_none()
    before_version = before.lock_version if before else None

    r2 = client.post(
        f"/api/learning/plans/{plan_id}/adjust",
        headers=h,
        json={"base_version": 1, "reason": "调整"},
    )
    assert r2.status_code in (200, 201)

    db.expire_all()
    after = db.execute(
        select(LearningPlan).where(LearningPlan.id == plan_id)
    ).scalar_one_or_none()
    after_version = after.lock_version if after else None

    assert after_version != before_version, (
        f"调整后 lock_version 没有变化：{before_version} → {after_version}"
    )


def test_confirm_rejects_invalid_task_status_and_negative_minutes(client, db, seeded):
    """任务状态只能由状态机推进；估时不得为负。"""
    _seed_knowledge(db)
    h = _login(client, seeded, "student")
    gid, draft = _make_goal_and_draft(client, db, seeded, "非法值")

    stages = draft.get("stages", [])
    if not stages or not stages[0].get("tasks"):
        pytest.skip("草案里没有任务，跳过")
    stages[0]["tasks"][0]["status"] = "completed"
    stages[0]["tasks"][0]["estimated_minutes"] = -999

    r = client.post(
        "/api/learning/plans/confirm",
        headers=h,
        json={"goal_id": gid, "draft": draft},
    )
    assert r.status_code in (400, 422), (
        f"非法状态与负数时长被接受：HTTP {r.status_code}"
    )


# ═════════════════════════════════════════════════════════════
# ⑦ 结构性约束：能力位关联表不得永远是空的
# ═════════════════════════════════════════════════════════════
def test_persisted_plan_links_tasks_to_skills(client, db, seeded):
    """落库的计划，任务必须真的关联到能力项。"""
    from app.models.learning import LearningTaskSkill

    _seed_knowledge(db)
    h = _login(client, seeded, "student")
    gid, draft = _make_goal_and_draft(client, db, seeded, "能力关联")

    r = client.post(
        "/api/learning/plans/confirm",
        headers=h,
        json={"goal_id": gid, "draft": draft},
    )
    assert r.status_code in (200, 201), r.text

    db.expire_all()
    tasks = db.execute(select(LearningTask)).scalars().all()
    assert len(tasks) == 3
    assert {(t.concepts[0].concept_id, t.skills[0].skill_id) for t in tasks} == {
        (f"kc_probe_{i}", f"sk_probe_{i}") for i in range(1, 4)
    }
    assert db.query(LearningTaskSkill).count() == 3


def test_model_tasks_keep_only_selected_skills(client, db, seeded, monkeypatch):
    _seed_knowledge(db)
    db.add(SkillConceptRelation(id="other", skill_id="sk_probe_2", concept_id="kc_probe_1"))
    db.commit()
    h = _login(client, seeded, "student")
    goal = client.post("/api/learning/goals", headers=h, json={"title": "测试目标"}).json()
    model_task = {"title": "线性代数练习", "skill_ids": ["sk_probe_2"]}
    monkeypatch.setattr("app.services.agent_llm.generate_plan_draft",
                        lambda *a, **kw: {"stages": [{"tasks": [model_task]}]})
    generated = client.post("/api/agents/learning-plans/generate", headers=h,
                            json={"goal_id": goal["id"], "required_skill_ids": ["sk_probe_1"]})
    data = generated.json()["data"]
    assert data["generated_by"] == "llm"
    saved = client.post("/api/learning/plans/confirm", headers=h,
                        json={"goal_id": goal["id"], "draft": data["draft"]})
    assert saved.status_code == 201, saved.text
    plan = client.get("/api/learning/plans/" + saved.json()["plan_id"], headers=h).json()
    task = plan["stages"][0]["tasks"][0]
    assert task["concept_ids"] == ["kc_probe_1"]
    assert task["skill_ids"] == ["sk_probe_1"]
