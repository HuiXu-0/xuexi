"""针对 B1–B5 修复项的回归测试。"""

from __future__ import annotations

import json
import uuid
from types import SimpleNamespace

from app.models.learning import LearningGoal, LearningPlan, LearningTask, PlanStage
from app.models.llm_providers import LlmProvider
from app.models.resources import Resource
from app.services import learning_service, llm_service, moderation_service, resource_search_service
from app.services.permission_service import load_user_context
from tests.conftest import auth_header


def _login(client, account: str, password: str) -> str:
    resp = client.post("/api/auth/login", json={"account": account, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


def test_b1_persist_and_adjust_plan_generate_unique_ids(client, db, seeded):
    """连续保存多份计划及调整版本时，stage/task 主键不得冲突，且 affects 同步重映射。"""
    token = _login(client, "student", seeded["password"])
    h = auth_header(token)

    goal_resp = client.post(
        "/api/learning/goals",
        headers=h,
        json={"title": "线性代数冲刺", "weekly_available_minutes": 360},
    )
    assert goal_resp.status_code == 201, goal_resp.text
    goal_id = goal_resp.json()["id"]

    draft = {
        "goal_id": goal_id,
        "version": 1,
        "assumptions": [
            {
                "id": "a_weekly",
                "text": "每周投入 360 分钟",
                "based_on": "目标设置",
                "editable": True,
                "affects": ["stage_01"],
            }
        ],
        "stages": [
            {
                "stage_id": "stage_01",
                "sequence": 1,
                "title": "基础准备",
                "objective": "掌握矩阵基础",
                "success_criteria": ["完成练习"],
                "tasks": [
                    {
                        "task_id": "task_01_01",
                        "title": "矩阵乘法练习",
                        "estimated_minutes": 180,
                        "status": "pending",
                        "completion_criteria": ["提交练习笔记"],
                        "evidence_required": ["note_submission"],
                        "depends_on": [],
                    },
                    {
                        "task_id": "task_01_02",
                        "title": "行列式复习",
                        "estimated_minutes": 180,
                        "status": "pending",
                        "completion_criteria": ["完成推导"],
                        "evidence_required": ["note_submission"],
                        "depends_on": ["task_01_01"],
                    },
                ],
            }
        ],
    }

    r1 = client.post(
        "/api/learning/plans/confirm",
        headers=h,
        json={"goal_id": goal_id, "draft": draft},
    )
    assert r1.status_code == 201, r1.text
    plan1_id = r1.json()["plan_id"]

    # 使用同一份含 stage_01/task_01_01 的草案调整计划，不得撞主键
    r2 = client.post(
        f"/api/learning/plans/{plan1_id}/adjust",
        headers=h,
        json={"base_version": 1, "reason": "增加复盘", "draft": draft},
    )
    assert r2.status_code == 200, r2.text
    plan2_id = r2.json()["plan_id"]
    assert plan2_id != plan1_id
    assert r2.json()["version"] == 2

    plan2 = db.get(LearningPlan, plan2_id)
    assert plan2 is not None
    stages2 = db.query(PlanStage).filter(PlanStage.plan_id == plan2_id).all()
    assert len(stages2) == 1
    assert stages2[0].id != "stage_01"

    assumptions2 = json.loads(plan2.assumptions)
    assert assumptions2[0]["affects"] == [stages2[0].id]

    tasks2 = db.query(LearningTask).filter(LearningTask.stage_id == stages2[0].id).all()
    assert len(tasks2) == 2
    assert all(t.id not in ("task_01_01", "task_01_02") for t in tasks2)
    dep_task = next(t for t in tasks2 if t.title == "行列式复习")
    first_task = next(t for t in tasks2 if t.title == "矩阵乘法练习")
    assert json.loads(dep_task.depends_on) == [first_task.id]


def test_b2_llm_chat_respects_max_tokens(db, monkeypatch):
    """llm_service.chat() 必须把调用方传入的 max_tokens 写入请求体。"""
    provider = LlmProvider(
        id=f"llmp_{uuid.uuid4().hex[:8]}",
        code="test_openai",
        name="Test OpenAI",
        protocol="openai",
        base_url="https://api.example.com",
        api_key_enc=llm_service.encrypt_key("sk-test-1234567890"),
        default_model="test-model",
        enabled=True,
        is_active=True,
    )
    db.add(provider)
    db.commit()

    captured = {}

    class _FakeResp:
        status_code = 200
        text = "{}"

        def json(self):
            return {
                "model": "test-model",
                "choices": [{"message": {"content": '{"ok": true}'}}],
                "usage": {"total_tokens": 12},
            }

    class _FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, headers=None, json=None):
            captured["url"] = url
            captured["json"] = json
            return _FakeResp()

    monkeypatch.setattr(llm_service.httpx, "Client", _FakeClient)

    reply = llm_service.chat(db, system="sys", user="usr", max_tokens=2000)
    assert reply.text == '{"ok": true}'
    assert captured["json"]["max_tokens"] == 2000


def test_b3_reconcile_llm_draft_splits_stage_minutes(db, seeded):
    """reconcile_llm_draft 不得把阶段周时长乘以任务数。"""
    student_id = seeded["accounts"]["student"]
    ctx = load_user_context(db, student_id)
    goal = LearningGoal(
        id=f"goal_{uuid.uuid4().hex[:8]}",
        user_id=student_id,
        title="数据结构",
        goal_type="skill_learning",
        target_outcomes="[]",
        weekly_available_minutes=360,
        constraints="[]",
        status="active",
    )
    db.add(goal)
    db.commit()

    fallback = {
        "goal_id": goal.id,
        "version": 1,
        "status": "draft",
        "assumptions": [{"id": "a1", "text": "每周360分钟", "based_on": "默认", "editable": True, "affects": ["stage_01"]}],
        "stages": [],
        "coverage": {"missing_resources": [], "mastered_concepts": [], "to_learn_concepts": []},
        "total_minutes": 0,
    }
    raw_llm = {
        "stages": [
            {
                "title": "线性表",
                "objective": "掌握数组与链表",
                "weekly_minutes": 360,
                "tasks": [
                    {"title": "任务1", "completion_criteria": "完成1"},
                    {"title": "任务2", "completion_criteria": "完成2"},
                    {"title": "任务3", "completion_criteria": "完成3"},
                ],
                "resource_refs": [],
            }
        ],
        "assumptions": [{"text": "每周投入6小时", "based_on": "目标"}],
        "risks": [],
    }

    reconciled = learning_service.reconcile_llm_draft(
        db, ctx, raw_llm, goal=goal, fallback=fallback
    )
    tasks = reconciled["stages"][0]["tasks"]
    assert [t["estimated_minutes"] for t in tasks] == [120, 120, 120]
    assert reconciled["total_minutes"] == 360
    assert learning_service.validate_plan(db, ctx, reconciled, goal) == []


def test_b4_active_model_name_reuses_passed_session(db, monkeypatch):
    """传入 db 时，_active_model_name 不得额外打开未关闭的 SessionLocal。"""
    provider = LlmProvider(
        id=f"llmp_{uuid.uuid4().hex[:8]}",
        code="builtin",
        name="Builtin",
        protocol="anthropic",
        base_url="https://api.example.com",
        api_key_enc=llm_service.encrypt_key("sk-test-1234567890"),
        default_model="mimo-v2.6-flash",
        enabled=True,
        is_active=True,
    )
    db.add(provider)
    db.commit()

    def _forbid_session_local():
        raise AssertionError("传入 db 时不应调用 SessionLocal()")

    monkeypatch.setattr(moderation_service, "SessionLocal", _forbid_session_local)
    assert moderation_service._active_model_name(db) == "builtin:mimo-v2.6-flash"


def test_b5_fulltext_search_and_unrelated_query_empty(client, db, seeded):
    """检索应真正走 MySQL ngram 全文索引，且无关查询不应返回无关条目。"""
    r_math = Resource(
        id=f"res_{uuid.uuid4().hex[:8]}",
        resource_type="platform_note",
        title="线性代数特征值与矩阵分解笔记",
        summary="包含特征多项式与SVD分解推导",
        status="published",
        visibility="public",
        ft_search_text="线性代数 特征值 矩阵分解 SVD",
    )
    r_hw = Resource(
        id=f"res_{uuid.uuid4().hex[:8]}",
        resource_type="project_case",
        title="STM32 嵌入式电机控制实战",
        summary="PWM 与编码器 PID 闭环调试",
        status="published",
        visibility="public",
        ft_search_text="STM32 嵌入式 电机控制 PID PWM",
    )
    db.add_all([r_math, r_hw])
    db.commit()

    ft_hits = resource_search_service._fulltext_search(db, "线性代数", limit=10)
    assert any(rid == r_math.id and score > 0 for rid, score in ft_hits)

    resp = client.post("/api/agents/search", json={"query": "线性代数"})
    assert resp.status_code == 200, resp.text
    items = [
        item
        for grp in resp.json()["data"]["groups"]
        for item in grp["items"]
    ]
    ids = [i["resource_id"] for i in items]
    assert r_math.id in ids
    assert r_hw.id not in ids

    empty_resp = client.post("/api/agents/search", json={"query": "量子纠缠密码学拓扑"})
    assert empty_resp.status_code == 200, empty_resp.text
    assert empty_resp.json()["data"]["total"] == 0
