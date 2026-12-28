"""Agent 提示词管理：版本化保存、回滚、恢复默认、管理员权限与运行时生效。"""

from __future__ import annotations

from app.models.audit import AuditEvent
from app.services import agent_llm, llm_service, prompt_service
from app.services.prompt_defaults import DEFAULT_PROMPTS


def _login(client, seeded, role: str = "admin") -> dict[str, str]:
    res = client.post("/api/auth/login", json={"account": role, "password": seeded["password"]})
    assert res.status_code == 200, res.text
    return {"Authorization": "Bearer " + res.json()["access_token"]}


def test_prompt_management_requires_admin(client, seeded):
    student = _login(client, seeded, "student")
    assert client.get("/api/admin/agent-prompts", headers=student).status_code == 403
    assert client.post(
        "/api/admin/agent-prompts/search",
        headers=student,
        json={"content": "x" * 30, "reason": "测试"},
    ).status_code == 403


def test_default_prompts_are_initialized_and_listed(client, seeded):
    admin = _login(client, seeded, "admin")
    res = client.get("/api/admin/agent-prompts", headers=admin)
    assert res.status_code == 200, res.text
    items = res.json()["items"]
    assert {i["agent_key"] for i in items} == {"search", "moderation", "planner"}
    by_key = {i["agent_key"]: i for i in items}
    assert by_key["search"]["version"] == 1
    assert by_key["moderation"]["system_prompt"] == DEFAULT_PROMPTS["moderation"]
    assert by_key["planner"]["max_chars"] == prompt_service.MAX_PROMPT_CHARS

    versions = client.get("/api/admin/agent-prompts/search/versions", headers=admin)
    assert versions.status_code == 200
    assert len(versions.json()["items"]) == 1
    assert versions.json()["items"][0]["is_active"] is True


def test_save_prompt_creates_new_version_with_audit(client, seeded, db):
    admin = _login(client, seeded, "admin")
    content = DEFAULT_PROMPTS["search"] + "\n- 额外规则：遇到竞赛类查询时优先返回官方通知。"
    saved = client.post(
        "/api/admin/agent-prompts/search",
        headers=admin,
        json={"content": content, "reason": "补充竞赛查询规则"},
    )
    assert saved.status_code == 200, saved.text
    body = saved.json()
    assert body["version"] == 2
    assert body["system_prompt"] == content

    versions = client.get("/api/admin/agent-prompts/search/versions", headers=admin).json()["items"]
    assert [v["version"] for v in versions] == [2, 1]
    assert versions[0]["is_active"] is True and versions[0]["change_reason"] == "补充竞赛查询规则"
    assert versions[1]["system_prompt"] == DEFAULT_PROMPTS["search"]

    event = (
        db.query(AuditEvent)
        .filter(AuditEvent.action == "agent.prompt_update", AuditEvent.target_id == "search")
        .first()
    )
    assert event is not None and "竞赛" in event.reason


def test_prompt_validation_requires_content_and_reason(client, seeded):
    admin = _login(client, seeded, "admin")
    assert client.post(
        "/api/admin/agent-prompts/search",
        headers=admin,
        json={"content": "   ", "reason": "空内容"},
    ).status_code == 422
    assert client.post(
        "/api/admin/agent-prompts/search",
        headers=admin,
        json={"content": "太短", "reason": "太短"},
    ).status_code == 422
    assert client.post(
        "/api/admin/agent-prompts/search",
        headers=admin,
        json={"content": DEFAULT_PROMPTS["search"], "reason": ""},
    ).status_code == 422
    assert client.post(
        "/api/admin/agent-prompts/not-an-agent",
        headers=admin,
        json={"content": "x" * 30, "reason": "不存在"},
    ).status_code == 422


def test_rollback_and_reset_default_keep_history(client, seeded):
    admin = _login(client, seeded, "admin")
    custom = "你是校园学习平台的搜索意图解析器。自定义版本，必须输出 JSON。"
    client.post(
        "/api/admin/agent-prompts/planner",
        headers=admin,
        json={"content": custom, "reason": "换一版规划提示词"},
    )

    rolled = client.post(
        "/api/admin/agent-prompts/planner/rollback",
        headers=admin,
        json={"version": 1, "reason": "自定义版本效果不好"},
    )
    assert rolled.status_code == 200, rolled.text
    assert rolled.json()["version"] == 3
    assert rolled.json()["system_prompt"] == DEFAULT_PROMPTS["planner"]

    missing = client.post(
        "/api/admin/agent-prompts/planner/rollback",
        headers=admin,
        json={"version": 99, "reason": "不存在"},
    )
    assert missing.status_code == 404

    reset = client.post(
        "/api/admin/agent-prompts/planner/reset-default",
        headers=admin,
        json={"reason": "恢复内置默认"},
    )
    assert reset.status_code == 200
    assert reset.json()["version"] == 4
    versions = client.get("/api/admin/agent-prompts/planner/versions", headers=admin).json()["items"]
    assert len(versions) == 4


def test_agent_runtime_uses_active_prompt_version(db, seeded, monkeypatch):
    # 保存一版自定义搜索提示词（ensure_defaults 会先建 v1，新版本为 v2）
    saved = prompt_service.save_prompt_version(
        db,
        agent_key="search",
        content="你是校园学习平台的搜索意图解析器。特别版提示词：优先识别数学类查询。",
        reason="运行时测试",
        created_by="u_admin",
    )
    assert saved["version"] == 2

    captured: dict = {}
    state = {
        "text": (
            '{"topics": ["数学"], "resource_types": [], "difficulty": [], '
            '"expanded_terms": [], "intent_type": "learning_goal", '
            '"is_complex": false, "clarification_needed": false, '
            '"clarification_question": ""}'
        )
    }

    def fake_chat(_db, **kwargs):
        captured.update(kwargs)
        return type("Reply", (), {"text": state["text"]})()

    monkeypatch.setattr(llm_service, "chat", fake_chat)
    agent_llm.parse_intent(db, "想学数学")
    assert "特别版提示词" in captured["system"]
    assert captured["prompt_version"] == "v2"

    # 审核 Agent：数据库提示词生效，并自动追加启用中的语义规则
    from app.services import moderation_rules

    prompt_service.save_prompt_version(
        db,
        agent_key="moderation",
        content="你是校园学习平台的审核助手。特别版审核提示词：严格检查广告。",
        reason="审核运行时测试",
        created_by="u_admin",
    )
    monkeypatch.setattr(
        moderation_rules,
        "get_enabled_rules",
        lambda _db: [type("R", (), {
            "name": "测试语义规则",
            "scope": "全部文字字段",
            "severity": "medium",
            "rule_type": "semantic",
            "body": "禁止发布外部引流广告",
        })()],
    )
    captured.clear()
    state["text"] = (
        '{"recommendation": "review", "risk_categories": [], "risk_level": "low", '
        '"evidence": [], "uncertainty_reasons": [], "reasoning": "ok"}'
    )
    agent_llm.analyze_content(db, {"title": "测试", "body": "正文"})
    assert "特别版审核提示词" in captured["system"]
    assert "禁止发布外部引流广告" in captured["system"]
    assert captured["prompt_version"] == "v2"
