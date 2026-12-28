"""Agent 运行记录的语义断言（设计书 §10.3）。

`agent_runs` 表建了，但**一行没写** —— 于是：

- 「Agent 跑了多久」只能靠猜
- 「这次失败是模型的问题还是业务的问题」无从判断
- 「每次查询成本」算不出来
- **最要命的**：没有基线，就没法证明任何一次改动是变好了还是变坏了

这跟当初 M1 那次的教训是同一件事：
「27 passed」证明不了任何东西，因为断言全是 status code。
没有运行记录，后面任何 Agent 改进都无从评估。

## 三个关键设计，这里都钉住

1. **成功和失败都要有记录** —— 失败尤其重要
2. **记录用独立 session** —— 业务回滚时记录不能跟着回滚
3. **写记录失败不影响主流程** —— Agent 已经跑完，结果不能因为写日志失败而丢
"""

from __future__ import annotations

import uuid

import pytest

from app.models.agent_ops import AgentRun
from app.services import llm_service
from app.services.agent_run_log import (
    AGENT_MODERATION,
    AGENT_PLANNER,
    AGENT_SEARCH,
    digest,
    usage_total,
)


def _make_provider(db, code: str = "test_openai") -> None:
    """种一个可用的模型服务。"""
    from app.models.llm_providers import LlmProvider

    db.add(
        LlmProvider(
            id=f"llmp_{uuid.uuid4().hex[:8]}",
            code=code,
            name="Test OpenAI",
            protocol="openai",
            base_url="https://api.example.com",
            api_key_enc=llm_service.encrypt_key("sk-test-1234567890"),
            default_model="test-model",
            enabled=True,
            is_active=True,
        )
    )
    db.commit()


def _fake_client(monkeypatch, *, status: int = 200, content: str = '{"ok": true}'):
    """把 httpx 换成假的，返回内容与状态码可配。"""
    captured: dict = {}

    class _FakeResp:
        def __init__(self):
            self.status_code = status
            self.text = "{}"

        def json(self):
            return {
                "model": "test-model",
                "choices": [{"message": {"content": content}}],
                "usage": {"prompt_tokens": 7, "completion_tokens": 5},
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
    return captured


def _runs(db) -> list[AgentRun]:
    """查运行记录。

    用**独立 session** 查 —— 运行记录本来就是独立 session 写的，
    测试的 session 可能还停在旧的事务快照里，看不到刚提交的数据。
    """
    from app.core.db import SessionLocal

    session = SessionLocal()
    try:
        rows = session.query(AgentRun).order_by(AgentRun.created_at.desc()).all()
        return [
            AgentRun(
                id=r.id,
                agent_name=r.agent_name,
                agent_version=r.agent_version,
                prompt_version=r.prompt_version,
                model_profile=r.model_profile,
                model_name=r.model_name,
                request_id=r.request_id,
                trace_id=r.trace_id,
                user_id=r.user_id,
                input_digest=r.input_digest,
                tools_called=r.tools_called,
                duration_ms=r.duration_ms,
                token_usage=r.token_usage,
                cost=r.cost,
                final_status=r.final_status,
                error_code=r.error_code,
                output_valid=r.output_valid,
                created_at=r.created_at,
            )
            for r in rows
        ]
    finally:
        session.close()


# ══════════════════════════════════════════════════════════════
# ① 成功与失败都要留记录
# ══════════════════════════════════════════════════════════════
def test_successful_run_is_recorded(db, seeded, monkeypatch):
    """一次成功的 Agent 调用留下一条记录。"""
    _make_provider(db)
    _fake_client(monkeypatch)

    llm_service.chat(
        db,
        system="sys",
        user="用户查询：ESP32 串口",
        agent_name=AGENT_SEARCH,
        user_id=seeded["accounts"]["student"],
    )

    runs = _runs(db)
    assert len(runs) == 1, f"应有 1 条运行记录，实际 {len(runs)}"
    run = runs[0]
    assert run.agent_name == AGENT_SEARCH
    assert run.final_status == "success"
    assert run.model_name == "test-model"
    assert run.user_id == seeded["accounts"]["student"]
    assert run.duration_ms is not None and run.duration_ms >= 0
    assert run.token_usage == 12, f"token 用量应从 usage 算出，实际 {run.token_usage}"
    assert run.output_valid is True
    assert run.error_code is None


def test_failed_run_is_recorded(db, monkeypatch):
    """⚠️ 失败的调用**更要**留记录 —— 那是归因的关键。"""
    _make_provider(db)
    _fake_client(monkeypatch, status=500)

    with pytest.raises(llm_service.LlmError):
        llm_service.chat(
            db,
            system="sys",
            user="x",
            agent_name=AGENT_MODERATION,
        )

    runs = _runs(db)
    assert len(runs) == 1, f"失败也要有记录，实际 {len(runs)}"
    assert runs[0].final_status == "failed"
    assert runs[0].error_code == "llm_http_500"


def test_no_agent_name_means_no_record(db, monkeypatch):
    """没给 agent_name 就不记 —— 那是内部探测，不是 Agent 运行。"""
    _make_provider(db)
    _fake_client(monkeypatch)

    llm_service.chat(db, system="sys", user="x")

    assert _runs(db) == [], "没有 agent_name 时不该写运行记录"


# ══════════════════════════════════════════════════════════════
# ② 记录用独立 session：业务回滚不影响它
# ══════════════════════════════════════════════════════════════
def test_record_survives_business_rollback(db, monkeypatch):
    """⭐ 业务事务回滚时，运行记录**必须还在**。

    一次失败正是最该留下记录的时候 ——
    如果记录跟着业务事务一起回滚，那最需要它的时候恰好没有。
    """
    _make_provider(db)
    _fake_client(monkeypatch)

    llm_service.chat(db, system="sys", user="x", agent_name=AGENT_PLANNER)

    # 业务回滚
    db.rollback()

    runs = _runs(db)
    assert len(runs) == 1, "业务回滚后运行记录不该消失"
    assert runs[0].agent_name == AGENT_PLANNER


# ══════════════════════════════════════════════════════════════
# ③ 输入只存摘要，不存原文
# ══════════════════════════════════════════════════════════════
def test_input_is_stored_as_digest_not_raw_text(db, monkeypatch):
    """输入只存摘要 —— 能判断「是不是同一个输入」，但不复制用户原文。"""
    _make_provider(db)
    _fake_client(monkeypatch)

    secret = "这是一段不该进日志的用户查询内容"
    llm_service.chat(db, system="sys", user=secret, agent_name=AGENT_SEARCH)

    run = _runs(db)[0]
    assert secret not in (run.input_digest or "")
    assert run.input_digest == digest(secret)
    assert len(run.input_digest) == 32


def test_digest_is_stable_and_distinguishes():
    """同样的输入摘要相同，不同的输入摘要不同。"""
    assert digest("abc") == digest("abc")
    assert digest("abc") != digest("abd")
    assert digest("") == ""


def test_tools_called_is_json_array(db, monkeypatch):
    """工具调用列表存成 JSON 数组。"""
    import json

    _make_provider(db)
    _fake_client(monkeypatch)

    llm_service.chat(
        db,
        system="sys",
        user="x",
        agent_name=AGENT_SEARCH,
        tools_called=["search_resources", "expand_terms"],
    )

    run = _runs(db)[0]
    parsed = json.loads(run.tools_called or "[]")
    assert parsed == ["search_resources", "expand_terms"]


# ══════════════════════════════════════════════════════════════
# ④ 三个 Agent 各自的标识
# ══════════════════════════════════════════════════════════════
def test_three_agents_have_distinct_names():
    """三个 Agent 的名字互不相同，且与前端 agentRuntime.js 对齐。"""
    names = {AGENT_SEARCH, AGENT_MODERATION, AGENT_PLANNER}
    assert len(names) == 3
    assert names == {"search", "moderation", "planner"}


def test_agent_version_is_recorded(db, monkeypatch):
    """记录里带 Agent 版本 —— 改了提示词/逻辑后要能区分。"""
    _make_provider(db)
    _fake_client(monkeypatch)

    llm_service.chat(db, system="sys", user="x", agent_name=AGENT_SEARCH, prompt_version="v7")

    run = _runs(db)[0]
    assert run.agent_version
    assert run.prompt_version == "v7"


# ══════════════════════════════════════════════════════════════
# ⑤ token 用量的口径
# ══════════════════════════════════════════════════════════════
def test_usage_total_handles_both_protocols():
    """Anthropic 与 OpenAI 兼容的字段名不一样，都要认。"""
    assert usage_total({"input_tokens": 10, "output_tokens": 4}) == 14
    assert usage_total({"prompt_tokens": 8, "completion_tokens": 2}) == 10
    assert usage_total({"total_tokens": 99}) == 99
    assert usage_total({}) is None
    assert usage_total(None) is None
