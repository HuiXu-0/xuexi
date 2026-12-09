"""管理端读接口的语义断言。

管理端 9 个页面里，此前只有 3 个接了后端（账号、审计、模型服务），
其余 6 个（概览 / 举报 / 通知 / 反馈 / 规则 / Agent）读的是前端静态数据 ——
数据库里明明有对应的表与内容，界面却显示着写死的假数据。

另外 `applyAdminAction` 早前只往浏览器内存写审计记录，**刷新就没了**；
`POST /api/admin/actions` 让动作真的落进 audit_events。
"""

from __future__ import annotations

import json
from datetime import datetime

from app.models.agent_ops import AgentConfig, AgentFeedback, AgentRun
from app.models.audit import AuditEvent
from app.models.moderation import ModerationRule, Report
from app.models.resources import Resource, ResourceOfficialNotice


def _login(client, seeded, role="admin") -> dict:
    r = client.post(
        "/api/auth/login",
        json={"account": role, "password": seeded["password"]},
    )
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _seed_minimal(db) -> None:
    """给每张表各放一条，接口才有东西可读。"""
    now = datetime.now()
    rid = "res_admin_probe"
    db.add(
        Resource(
            id=rid,
            resource_type="official_notice",
            title="关于期末考试安排",
            summary="教务处通知",
            status="published",
            visibility="campus",
            license_code="all_rights_reserved",
            source_type="admin",
            author_id="u_admin",
            created_by="u_admin",
            version=1,
            ft_search_text="关于期末考试安排 教务处通知",
            created_at=now,
            updated_at=now,
        )
    )
    db.add(
        ResourceOfficialNotice(
            resource_id=rid,
            publisher_org="教务处",
            importance="high",
            pinned=True,
            body="考试安排详见附件。",
        )
    )
    db.add(
        ModerationRule(
            id="mr_probe",
            name="必填字段缺失",
            rule_type="deterministic",
            scope="全部提交字段",
            severity="high",
            enabled=True,
            body="标题与正文不得为空",
            created_at=now,
        )
    )
    db.add(
        Report(
            id="rep_probe",
            reporter_id="u_student",
            target_type="platform_note",
            target_id="res_admin_probe",
            reason="内容涉嫌抄袭",
            status="submitted",
            created_at=now,
        )
    )
    db.add(
        AgentFeedback(
            id="fb_probe",
            agent_name="moderation_agent",
            target_type="platform_note",
            target_id="res_admin_probe",
            feedback_type="false_positive",
            reason_code="not_spam",
            reason_text="这是正常笔记",
            severity="low",
            status="new",
            created_at=now,
        )
    )
    db.add(
        AgentRun(
            id="run_probe",
            agent_name="search_agent",
            model_name="mimo-v2.6-flash",
            request_id="req_probe",
            duration_ms=120,
            token_usage=800,
            final_status="success",
            created_at=now,
        )
    )
    db.commit()


# ═════════════════════════════════════════════════════════════
# ① 权限
# ═════════════════════════════════════════════════════════════
def test_admin_views_reject_non_admin(client, db, seeded):
    """学生访问管理端数据 → 403。"""
    for path in (
        "/api/admin/overview",
        "/api/admin/notices",
        "/api/admin/feedback",
        "/api/admin/reports",
        "/api/admin/rules",
        "/api/admin/agents/runs",
        "/api/admin/config",
    ):
        r = client.get(path, headers=_login(client, seeded, "student"))
        assert r.status_code == 403, f"{path} 对学生应返回 403，实际 {r.status_code}"


# ═════════════════════════════════════════════════════════════
# ② 概览
# ═════════════════════════════════════════════════════════════
def test_overview_counts_match_database(client, db, seeded):
    """概览的数字要与库里一致（不能是写死的前端常量）。"""
    _seed_minimal(db)
    r = client.get("/api/admin/overview", headers=_login(client, seeded, "admin"))
    assert r.status_code == 200, r.text
    data = r.json()

    from app.models.users import User

    assert data["users"]["total"] == db.query(User).count()
    assert data["resources"]["total"] == db.query(Resource).count()
    assert data["resources"]["published"] == 1
    assert data["moderation"]["open_reports"] == 1
    assert data["moderation"]["open_feedback"] == 1
    assert data["agent"]["runs_total"] == 1


# ═════════════════════════════════════════════════════════════
# ③ 六个列表接口
# ═════════════════════════════════════════════════════════════
def test_notices_endpoint_returns_real_notices(client, db, seeded):
    """通知接口要返回库里的通知（含发布单位、重要程度、置顶）。"""
    _seed_minimal(db)
    r = client.get("/api/admin/notices", headers=_login(client, seeded, "admin"))
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    assert items, "通知接口返回空"
    first = items[0]
    assert first["title"] == "关于期末考试安排"
    assert first["publisher_org"] == "教务处"
    assert first["importance"] == "high"
    assert first["pinned"] is True


def test_feedback_endpoint_returns_real_feedback(client, db, seeded):
    """反馈接口要返回库里的反馈。"""
    _seed_minimal(db)
    r = client.get("/api/admin/feedback", headers=_login(client, seeded, "admin"))
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    assert items, "反馈接口返回空"
    assert items[0]["reason_code"] == "not_spam"
    assert items[0]["status"] == "new"


def test_reports_endpoint_returns_real_reports(client, db, seeded):
    """举报接口要返回库里的举报。"""
    _seed_minimal(db)
    r = client.get("/api/admin/reports", headers=_login(client, seeded, "admin"))
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    assert items, "举报接口返回空"
    assert items[0]["reason"] == "内容涉嫌抄袭"
    assert items[0]["status"] == "submitted"


def test_rules_endpoint_returns_rules_with_version(client, db, seeded):
    """规则接口要返回规则与当前版本号。"""
    _seed_minimal(db)
    r = client.get("/api/admin/rules", headers=_login(client, seeded, "admin"))
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    assert items, "规则接口返回空"
    rule = next((x for x in items if x["rule_id"] == "mr_probe"), None)
    assert rule is not None, "刚建的规则没出现在接口结果里"
    assert rule["enabled"] is True
    assert rule["version"] >= 1


def test_agent_runs_endpoint_returns_runs(client, db, seeded):
    """Agent 运行记录接口要返回真实记录（含耗时与最终状态）。"""
    _seed_minimal(db)
    r = client.get("/api/admin/agents/runs", headers=_login(client, seeded, "admin"))
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    assert items, "Agent 运行接口返回空"
    assert items[0]["agent_name"] == "search_agent"
    assert items[0]["duration_ms"] == 120
    assert items[0]["final_status"] == "success"


def test_config_endpoint_reports_active_provider(client, db, seeded):
    """配置接口要报告当前启用的模型服务。"""
    r = client.get("/api/admin/config", headers=_login(client, seeded, "admin"))
    assert r.status_code == 200, r.text
    data = r.json()
    assert "llm" in data and "moderation" in data
    assert isinstance(data["llm"]["providers"], list)
    assert data["moderation"]["rules_total"] >= 0


# ═════════════════════════════════════════════════════════════
# ④ 通用动作：真的落库
# ═════════════════════════════════════════════════════════════
def test_admin_action_writes_audit_event(client, db, seeded):
    """管理端动作要真的写进 audit_events（早前只写浏览器内存，刷新即丢）。"""
    before = db.query(AuditEvent).count()
    r = client.post(
        "/api/admin/actions",
        headers=_login(client, seeded, "admin"),
        json={
            "action": "notice.publish",
            "target_type": "notice",
            "target_id": "res_admin_probe",
            "reason": "期末考试安排已确认，需要发布。",
            "result": "已发布",
        },
    )
    assert r.status_code == 200, r.text
    assert r.json()["id"]

    after = db.query(AuditEvent).count()
    assert after == before + 1, "动作没有写进审计表"

    event = (
        db.query(AuditEvent)
        .filter(AuditEvent.action == "notice.publish")
        .order_by(AuditEvent.created_at.desc())
        .first()
    )
    assert event is not None
    assert event.actor_id == "u_admin"
    assert "期末考试安排" in event.reason


def test_admin_action_requires_reason(client, db, seeded):
    """理由必填（设计书 §7.2.2）。"""
    before = db.query(AuditEvent).count()
    r = client.post(
        "/api/admin/actions",
        headers=_login(client, seeded, "admin"),
        json={
            "action": "notice.publish",
            "target_type": "notice",
            "reason": "   ",
        },
    )
    assert r.status_code == 422, f"空理由应被拒，实际 {r.status_code}"
    assert db.query(AuditEvent).count() == before, "被拒的动作不该留下审计记录"


def test_admin_action_rejects_non_admin(client, db, seeded):
    """学生不能写审计。"""
    r = client.post(
        "/api/admin/actions",
        headers=_login(client, seeded, "student"),
        json={
            "action": "notice.publish",
            "target_type": "notice",
            "reason": "随便写一条",
        },
    )
    assert r.status_code == 403, f"学生应被拒，实际 {r.status_code}"


# ═════════════════════════════════════════════════════════════
# ⑦ Agent 平台配置
# ═════════════════════════════════════════════════════════════
def _seed_agent_config(db, key: str = "moderation") -> None:
    from app.models.agent_ops import AgentConfig

    db.add(
        AgentConfig(
            agent_key=key,
            enabled=True,
            threshold=0.75,
            scope="内容审核（笔记 / 帖子）",
            note="测试配置",
            updated_at=datetime.now(),
        )
    )
    db.commit()


def test_agent_config_endpoint_returns_config(client, db, seeded):
    """Agent 配置接口要返回库里的配置。"""
    _seed_agent_config(db)
    r = client.get("/api/admin/agents/config", headers=_login(client, seeded, "admin"))
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    assert items, "Agent 配置接口返回空"
    cfg = next((x for x in items if x["agent_key"] == "moderation"), None)
    assert cfg is not None, "刚建的配置没出现在接口结果里"
    assert cfg["threshold"] == 0.75
    assert cfg["enabled"] is True


def test_agent_config_update_persists_and_writes_audit(client, db, seeded):
    """调阈值要真的存下来，并留下审计记录。

    早前这些值写在前端的 agentConfigSeeds 里 —— 管理员调了刷新就回默认值，
    而且服务器上根本没有这份配置。
    """
    _seed_agent_config(db)
    before = db.query(AuditEvent).count()

    r = client.put(
        "/api/admin/agents/config/moderation",
        headers=_login(client, seeded, "admin"),
        json={"threshold": 0.9, "reason": "误判率上升，先收紧阈值。"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["threshold"] == 0.9

    # 值真的存下来了
    cfg = db.get(AgentConfig, "moderation")
    assert cfg.threshold == 0.9

    # 审计也留了痕
    assert db.query(AuditEvent).count() == before + 1
    event = (
        db.query(AuditEvent)
        .filter(AuditEvent.action == "agent.config_update")
        .order_by(AuditEvent.created_at.desc())
        .first()
    )
    assert event is not None, "配置变更没有写审计"
    assert "误判率上升" in event.reason


def test_agent_config_update_requires_reason(client, db, seeded):
    """理由必填 —— 阈值是高影响参数。"""
    _seed_agent_config(db)
    r = client.put(
        "/api/admin/agents/config/moderation",
        headers=_login(client, seeded, "admin"),
        json={"threshold": 0.9},
    )
    assert r.status_code == 422, f"空理由应被拒，实际 {r.status_code}"


def test_agent_config_threshold_out_of_range_rejected(client, db, seeded):
    """阈值必须在 0~1 之间。"""
    _seed_agent_config(db)
    r = client.put(
        "/api/admin/agents/config/moderation",
        headers=_login(client, seeded, "admin"),
        json={"threshold": 5.0, "reason": "试试越界"},
    )
    assert r.status_code == 422, f"越界阈值应被拒，实际 {r.status_code}"


def test_agent_config_update_rejects_non_admin(client, db, seeded):
    """学生不能改平台配置。"""
    _seed_agent_config(db)
    r = client.put(
        "/api/admin/agents/config/moderation",
        headers=_login(client, seeded, "student"),
        json={"threshold": 0.9, "reason": "我想调阈值"},
    )
    assert r.status_code == 403, f"学生应被拒，实际 {r.status_code}"
