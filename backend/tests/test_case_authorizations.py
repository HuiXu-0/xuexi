"""案例推荐与展示范围授权的语义断言。

设计书 §6.3.3：「平台应保存学生对具体展示范围的确认记录。」
§6.3.4：「学生授权范围是最终公开范围的上限 —— 教师的拟发布范围只能收窄。」

本模块此前**没有任何写接口** —— 案例页的「接受推荐 / 拒绝 / 撤回」
全都写浏览器内存，刷新就没了，服务器上也没有推荐记录。

这里最要紧的断言是「**教师不能代学生确认**」：
代确认不是帮忙，是替别人决定公开什么。
"""

from __future__ import annotations

import json
from datetime import datetime

from app.models.audit import AuditEvent
from app.models.resources import Resource
from app.models.teacher_ops import ResourceCaseAuthorization


def _login(client, seeded, role="student") -> dict:
    r = client.post(
        "/api/auth/login",
        json={"account": role, "password": seeded["password"]},
    )
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _seed_case(db, case_id: str = "case_probe", author_id: str = "u_student") -> None:
    """种一个项目案例。"""
    if db.get(Resource, case_id) is None:
        db.add(
            Resource(
                id=case_id,
                resource_type="project_case",
                title="测试案例",
                summary="案例摘要",
                status="published",
                visibility="campus",
                license_code="all_rights_reserved",
                author_id=author_id,
                created_by=author_id,
                created_at=datetime.now(),
            )
        )
        db.commit()


def _recommend(client, seeded, role="teacher", case_id="case_probe", **overrides):
    """发起一条推荐申请，返回响应体。"""
    payload = {
        "case_id": case_id,
        "reason": "复盘完整，对后续学习者有参考价值。",
        "scope": "campus",
        "sections": {"summary": "ask", "detail": "ask"},
    }
    payload.update(overrides)
    r = client.post(
        "/api/case-authorizations",
        headers=_login(client, seeded, role),
        json=payload,
    )
    return r


# ══════════════════════════════════════════════════════════════
# ① 发起推荐
# ══════════════════════════════════════════════════════════════
def test_teacher_can_recommend(client, db, seeded):
    """教师发起推荐：落库、状态 pending、挂在案例作者名下。"""
    _seed_case(db)
    r = _recommend(client, seeded, "teacher")
    assert r.status_code == 200, r.text
    aid = r.json()["authorization_id"]

    auth = db.get(ResourceCaseAuthorization, aid)
    assert auth is not None, "推荐申请没落库"
    assert auth.state == "pending"
    assert auth.case_id == "case_probe"
    assert auth.case_title == "测试案例"
    # 授权记录要挂在**案例作者**名下 —— 决定权在作者手里
    assert auth.student_id == "u_student"
    assert auth.confirmed_at is None

    # 未提的项要补成 ask（待作者确认），不能替作者做决定
    sections = json.loads(auth.sections)
    assert sections["summary"] == "ask"
    assert sections["contact"] == "ask"
    assert set(sections.keys()) == {
        "summary",
        "cover",
        "video",
        "detail",
        "doc",
        "code",
        "contact",
        "members",
    }


def test_sections_ignore_unknown_key_and_state(client, db, seeded):
    """未知 key / 非法 state 被忽略，不该让整个申请失败。"""
    _seed_case(db)
    r = _recommend(
        client,
        seeded,
        "teacher",
        sections={"summary": "show", "不存在的项": "show", "detail": "乱写"},
    )
    assert r.status_code == 200, r.text
    aid = r.json()["authorization_id"]
    sections = json.loads(db.get(ResourceCaseAuthorization, aid).sections)
    assert sections["summary"] == "show"
    assert "不存在的项" not in sections
    assert sections["detail"] == "ask", "非法 state 应被忽略并回落 ask"


def test_recommend_requires_existing_case(client, db, seeded):
    """案例不存在。"""
    r = _recommend(client, seeded, "teacher", case_id="case_not_exist")
    assert r.status_code == 404, f"应 404，实际 {r.status_code}"


def test_recommend_rejects_non_case_resource(client, db, seeded):
    """不是项目案例的资源不能走推荐流程。"""
    _seed_case(db)
    db.add(
        Resource(
            id="res_not_case",
            resource_type="platform_note",
            title="一条通知",
            status="published",
            visibility="campus",
            license_code="all_rights_reserved",
            author_id="u_student",
            created_by="u_student",
            created_at=datetime.now(),
        )
    )
    db.commit()
    r = _recommend(client, seeded, "teacher", case_id="res_not_case")
    assert r.status_code == 400, f"应 400，实际 {r.status_code}"


def test_duplicate_pending_recommendation_rejected(client, db, seeded):
    """同一个案例不能有两条待确认的申请。"""
    _seed_case(db)
    assert _recommend(client, seeded, "teacher").status_code == 200
    r = _recommend(client, seeded, "teacher")
    assert r.status_code == 409, f"重复发起应被拒，实际 {r.status_code}"


def test_student_cannot_recommend_others_case(client, db, seeded):
    """学生不能推荐**别人**的案例（教师可以，案例作者本人也可以）。

    注意案例的作者得是别人 —— 作者本人推荐自己的案例是允许的
    （等于申请进入平台展示），拒绝没有任何道理。
    """
    _seed_case(db, case_id="case_by_teacher", author_id="u_teacher")
    r = _recommend(client, seeded, "student", case_id="case_by_teacher")
    assert r.status_code == 403, f"学生推荐他人案例应被拒，实际 {r.status_code}"


def test_author_can_recommend_own_case(client, db, seeded):
    """案例作者推荐自己的案例是允许的。"""
    _seed_case(db, case_id="case_by_student", author_id="u_student")
    r = _recommend(client, seeded, "student", case_id="case_by_student")
    assert r.status_code == 200, r.text
    assert r.json()["state"] == "pending"


def test_recommend_writes_audit(client, db, seeded):
    """发起推荐是留痕动作。"""
    _seed_case(db)
    before = db.query(AuditEvent).count()
    _recommend(client, seeded, "teacher")
    assert db.query(AuditEvent).count() == before + 1
    event = (
        db.query(AuditEvent)
        .filter(AuditEvent.action == "case.recommendation_create")
        .first()
    )
    assert event is not None, "发起推荐没写审计"


# ══════════════════════════════════════════════════════════════
# ② 学生决定（确认 / 拒绝）
# ══════════════════════════════════════════════════════════════
def _make_pending(client, db, seeded):
    _seed_case(db)
    r = _recommend(client, seeded, "teacher")
    assert r.status_code == 200, r.text
    return r.json()["authorization_id"]


def test_author_can_accept(client, db, seeded):
    """作者接受推荐 → accepted。"""
    aid = _make_pending(client, db, seeded)
    r = client.post(
        f"/api/case-authorizations/{aid}/decide",
        headers=_login(client, seeded, "student"),
        json={"decision": "accepted", "sections": {"summary": "show", "detail": "show"}},
    )
    assert r.status_code == 200, r.text
    assert r.json()["state"] == "accepted"

    auth = db.get(ResourceCaseAuthorization, aid)
    assert auth.state == "accepted"
    assert auth.confirmed_at is not None


def test_author_modifying_scope_gets_modified(client, db, seeded):
    """作者改了范围 → modified（不是 accepted）。"""
    aid = _make_pending(client, db, seeded)
    r = client.post(
        f"/api/case-authorizations/{aid}/decide",
        headers=_login(client, seeded, "student"),
        json={"decision": "accepted", "sections": {"summary": "show", "detail": "hidden"}},
    )
    assert r.status_code == 200, r.text
    assert r.json()["state"] == "modified", "调整过范围应记为 modified"


def test_author_can_reject(client, db, seeded):
    """作者拒绝 → rejected。"""
    aid = _make_pending(client, db, seeded)
    r = client.post(
        f"/api/case-authorizations/{aid}/decide",
        headers=_login(client, seeded, "student"),
        json={"decision": "rejected"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["state"] == "rejected"
    assert db.get(ResourceCaseAuthorization, aid).state == "rejected"


def test_teacher_cannot_confirm_for_author(client, db, seeded):
    """⚠️ 教师不能代学生确认（§6.3.3）。

    这是本模块最要紧的一条：代确认不是帮忙，
    是替别人决定公开什么。
    """
    aid = _make_pending(client, db, seeded)
    r = client.post(
        f"/api/case-authorizations/{aid}/decide",
        headers=_login(client, seeded, "teacher"),
        json={"decision": "accepted"},
    )
    assert r.status_code == 403, f"教师代确认应被拒，实际 {r.status_code}"
    assert db.get(ResourceCaseAuthorization, aid).state == "pending", "状态不该被改"


def test_admin_also_cannot_confirm_for_author(client, db, seeded):
    """管理员也不能代确认 —— 决定权只在作者手里。

    平台管理员可以推进审核环节，但不能替作者点头。
    """
    aid = _make_pending(client, db, seeded)
    r = client.post(
        f"/api/case-authorizations/{aid}/decide",
        headers=_login(client, seeded, "admin"),
        json={"decision": "accepted"},
    )
    assert r.status_code == 403, f"管理员代确认应被拒，实际 {r.status_code}"


def test_cannot_decide_twice(client, db, seeded):
    """已处理的申请不能再处理。"""
    aid = _make_pending(client, db, seeded)
    headers = _login(client, seeded, "student")
    assert client.post(
        f"/api/case-authorizations/{aid}/decide", headers=headers, json={"decision": "accepted"}
    ).status_code == 200
    r = client.post(
        f"/api/case-authorizations/{aid}/decide", headers=headers, json={"decision": "accepted"}
    )
    assert r.status_code == 409, f"重复处理应被拒，实际 {r.status_code}"


def test_bad_decision_rejected(client, db, seeded):
    """决定只能是 accepted / rejected。"""
    aid = _make_pending(client, db, seeded)
    r = client.post(
        f"/api/case-authorizations/{aid}/decide",
        headers=_login(client, seeded, "student"),
        json={"decision": "随便"},
    )
    assert r.status_code == 400, f"应 400，实际 {r.status_code}"


# ══════════════════════════════════════════════════════════════
# ③ 撤回部分授权
# ══════════════════════════════════════════════════════
def test_author_can_revoke_sections(client, db, seeded):
    """撤回 → revoked，被撤回的项变 hidden。"""
    aid = _make_pending(client, db, seeded)
    client.post(
        f"/api/case-authorizations/{aid}/decide",
        headers=_login(client, seeded, "student"),
        json={"decision": "accepted", "sections": {"summary": "show", "detail": "show", "code": "show"}},
    )
    r = client.post(
        f"/api/case-authorizations/{aid}/revoke",
        headers=_login(client, seeded, "student"),
        json={"sections": ["detail", "code"]},
    )
    assert r.status_code == 200, r.text
    assert r.json()["state"] == "revoked"

    sections = json.loads(db.get(ResourceCaseAuthorization, aid).sections)
    assert sections["detail"] == "hidden"
    assert sections["code"] == "hidden"
    assert sections["summary"] == "show", "没撤回的项不该受影响"


def test_non_author_cannot_revoke(client, db, seeded):
    """非作者不能撤回。"""
    aid = _make_pending(client, db, seeded)
    r = client.post(
        f"/api/case-authorizations/{aid}/revoke",
        headers=_login(client, seeded, "teacher"),
        json={"sections": ["detail"]},
    )
    assert r.status_code == 403, f"应 403，实际 {r.status_code}"


# ══════════════════════════════════════════════════════════════
# ④ 查询
# ══════════════════════════════════════════════════════════════
def test_mine_only_returns_own_records(client, db, seeded):
    """/mine 只返回「我是案例作者」的记录。"""
    _seed_case(db, case_id="case_mine", author_id="u_student")
    _seed_case(db, case_id="case_other", author_id="u_teacher")
    _recommend(client, seeded, "teacher", case_id="case_mine")
    _recommend(client, seeded, "teacher", case_id="case_other")

    r = client.get(
        "/api/case-authorizations/mine",
        headers=_login(client, seeded, "student"),
    )
    assert r.status_code == 200, r.text
    case_ids = [a["case_id"] for a in r.json()["items"]]
    assert "case_mine" in case_ids
    assert "case_other" not in case_ids, "不该看到别人案例的授权记录"


def test_case_authorization_defaults_to_none(client, db, seeded):
    """没有记录时返回 state=none + 8 项 ask。"""
    _seed_case(db)
    r = client.get(
        "/api/case-authorizations/case/case_probe",
        headers=_login(client, seeded, "student"),
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["state"] == "none"
    assert len(data["sections"]) == 8
    assert set(data["sections"].values()) == {"ask"}


def test_case_authorization_returns_record(client, db, seeded):
    """有记录时返回真实状态与范围。"""
    aid = _make_pending(client, db, seeded)
    r = client.get(
        "/api/case-authorizations/case/case_probe",
        headers=_login(client, seeded, "student"),
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["state"] == "pending"
    assert data["id"] == aid
    assert len(data["sections"]) == 8
