"""用户反馈的语义断言（设计书 §10.3 / §12.3）。

`agent_feedback` 表早就建好了，字段也齐全（分诊状态、原因码、严重程度、
处理结论），管理端的 `GET /api/admin/feedback` 也在读它 ——
但**没有创建接口**，前端只有演示弹窗。

于是那张表永远是空的，反馈闭环从入口就断了：
用户提的问题、发现的 Bug、改进建议，全都没有进系统的路。

## 两条不能破的规则

1. **提交者无权自己标记「已处理」** —— 那会绕过分诊流程
2. **三类归口要分清** —— Agent 判定 / 平台内容 / 功能建议
"""

from __future__ import annotations

import json

from app.models.agent_ops import AgentFeedback
from app.models.audit import AuditEvent


def _login(client, seeded, role="student") -> dict:
    r = client.post(
        "/api/auth/login",
        json={"account": role, "password": seeded["password"]},
    )
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _submit(client, seeded, role="student", **overrides):
    payload = {
        "kind": "platform_content",
        "reason_code": "content_inaccurate",
        "reason_text": "这篇笔记里的波特率写错了，应当是 115200。",
        "severity": "medium",
    }
    payload.update(overrides)
    return client.post(
        "/api/feedback",
        headers=_login(client, seeded, role),
        json=payload,
    )


# ══════════════════════════════════════════════════════════════
# ① 提交
# ══════════════════════════════════════════════════════════════
def test_submit_feedback_persists(client, db, seeded):
    """反馈真的落库。"""
    r = _submit(client, seeded)
    assert r.status_code == 201, r.text
    fid = r.json()["feedback_id"]

    fb = db.get(AgentFeedback, fid)
    assert fb is not None, "反馈没落库"
    assert fb.status == "new", "反馈一落库就该是待分诊"
    assert fb.user_id == seeded["accounts"]["student"]
    assert fb.reason_text.startswith("这篇笔记")
    assert fb.severity == "medium"
    assert fb.target_type == "resource"


def test_submit_requires_login(client, db, seeded):
    """未登录不能提交。"""
    r = client.post("/api/feedback", json={"reason_text": "x"})
    assert r.status_code == 401, f"未登录应被拒，实际 {r.status_code}"


def test_reason_text_required(client, db, seeded):
    """描述不能为空 —— 空反馈没法分诊。"""
    r = _submit(client, seeded, reason_text="")
    assert r.status_code == 422, f"空描述应被拒，实际 {r.status_code}"


def test_kind_vocab_enforced(client, db, seeded):
    """归口是受控词表。"""
    r = _submit(client, seeded, kind="随便什么")
    assert r.status_code == 400, f"应 400，实际 {r.status_code}"


def test_reason_code_vocab_enforced(client, db, seeded):
    """原因码是受控词表（§12.3 要求能按原因码归类）。"""
    r = _submit(client, seeded, reason_code="whatever")
    assert r.status_code == 400, f"应 400，实际 {r.status_code}"


def test_severity_vocab_enforced(client, db, seeded):
    """严重程度是受控词表。"""
    r = _submit(client, seeded, severity="critical")
    assert r.status_code == 400, f"应 400，实际 {r.status_code}"


def test_agent_result_needs_agent_name(client, db, seeded):
    """⚠️ 对 Agent 判定的反馈必须指明是哪个 Agent。

    否则管理员拿到一条反馈，不知道该去看哪次运行、哪条规则。
    """
    r = _submit(client, seeded, kind="agent_result", target_type="agent_run")
    assert r.status_code == 400, f"应 400，实际 {r.status_code}"

    ok = _submit(
        client,
        seeded,
        kind="agent_result",
        target_type="agent_run",
        agent_name="moderation",
        run_id="ar_x",
        feedback_type="false_positive",
    )
    assert ok.status_code == 201, ok.text


def test_submit_cannot_set_status(client, db, seeded):
    """⭐ 提交者无权自己标记「已处理」。

    §12.3 要求反馈能被分诊；要是提交者能直接写 status="resolved"，
    分诊流程就被绕过了 —— 管理员根本不知道这条反馈存在。
    """
    r = _submit(client, seeded, status="resolved")
    assert r.status_code == 201, r.text

    fid = r.json()["feedback_id"]
    fb = db.get(AgentFeedback, fid)
    assert fb.status == "new", f"提交时传 status 不该生效，实际 {fb.status}"
    assert fb.resolution_note is None
    assert fb.triaged_by is None


def test_submit_writes_audit(client, db, seeded):
    """提交反馈要留痕。"""
    before = db.query(AuditEvent).count()
    _submit(client, seeded)
    assert db.query(AuditEvent).count() == before + 1
    event = (
        db.query(AuditEvent).filter(AuditEvent.action == "feedback.submit").first()
    )
    assert event is not None, "提交反馈没写审计"


# ══════════════════════════════════════════════════════════════
# ② 查询我的
# ══════════════════════════════════════════════════════════════
def test_mine_lists_only_own_feedback(client, db, seeded):
    """只返回我提交的。"""
    _submit(client, seeded, "student")
    r = client.get(
        "/api/feedback/mine",
        headers=_login(client, seeded, "student"),
    )
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    assert len(items) == 1
    assert items[0]["user_id"] if "user_id" in items[0] else True
    assert items[0]["status"] == "new"

    other = client.get(
        "/api/feedback/mine",
        headers=_login(client, seeded, "teacher"),
    )
    assert other.json()["items"] == [], "不该看到别人的反馈"


def test_mine_reflects_kind(client, db, seeded):
    """归口要能从记录反推出来（前端按归口显示标签）。"""
    _submit(client, seeded, kind="platform_content")
    _submit(client, seeded, kind="feature_suggestion", reason_code="feature_missing")
    _submit(
        client,
        seeded,
        kind="agent_result",
        agent_name="moderation",
        target_type="agent_run",
    )

    r = client.get(
        "/api/feedback/mine",
        headers=_login(client, seeded, "student"),
    )
    kinds = {f["kind"] for f in r.json()["items"]}
    assert kinds == {"platform_content", "feature_suggestion", "agent_result"}


def test_mine_requires_login(client, db, seeded):
    """未登录不能查。"""
    r = client.get("/api/feedback/mine")
    assert r.status_code == 401, f"未登录应被拒，实际 {r.status_code}"


# ══════════════════════════════════════════════════════════════
# ③ 管理端能看到
# ══════════════════════════════════════════════════════════════
def test_admin_can_see_submitted_feedback(client, db, seeded):
    """管理员（分诊人）能看到学生提交的反馈。"""
    submitted = _submit(client, seeded, "student").json()["feedback_id"]

    r = client.get(
        "/api/admin/feedback",
        headers=_login(client, seeded, "admin"),
    )
    assert r.status_code == 200, r.text
    ids = [f["feedback_id"] for f in r.json()["items"]]
    assert submitted in ids, "管理员看不到刚提交的反馈"


def test_student_cannot_see_admin_feedback_list(client, db, seeded):
    """学生不能查全量反馈列表。"""
    r = client.get(
        "/api/admin/feedback",
        headers=_login(client, seeded, "student"),
    )
    assert r.status_code == 403, f"学生应被拒，实际 {r.status_code}"
