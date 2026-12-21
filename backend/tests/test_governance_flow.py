"""M10：每次请求独立连接会话，跨角色读回已提交的业务结果与审计。"""

from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.core.db import ensure_columns
from app.main import app
from app.models import (
    Appeal, AuditEvent, ForumGroup, ForumGroupMember, ForumPost,
    LearningActivity, ModerationCase, Report, Resource,
)


@pytest.fixture()
def api(seeded):
    # 不使用共用同一 db 的 client 夹具。SessionLocal 已由 conftest 指向测试库。
    with TestClient(app) as client:
        yield client


@pytest.fixture()
def headers(api, seeded):
    result = {}
    for role in ("student", "teacher", "admin"):
        login = api.post("/api/auth/login", json={"account": role, "password": seeded["password"]})
        assert login.status_code == 200
        result[role] = {"Authorization": "Bearer " + login.json()["access_token"]}
    return result


def _note(db, rid="note1", title="电路基础实验"):
    db.add(Resource(id=rid, title=title, author_id="u_student",
                    resource_type="platform_note", status="published"))
    db.commit()


def _case(db, status="rejected"):
    db.add(Resource(id="note1", title="电路实验", author_id="u_student",
                    resource_type="platform_note", status="removed"))
    db.add(ModerationCase(id="case1", content_type="platform_note", content_id="note1",
                          submitter_id="u_student", status=status))
    db.commit()


def _decision(api, headers, path, status, note, role="admin"):
    return api.patch(path, headers=headers[role], json={"status": status, "resolution_note": note})


def test_feedback_progress_and_audit(api, headers, db):
    student = headers["student"]
    created = api.post("/api/feedback", headers=student, json={"reason_text": "资料缺页"})
    assert created.status_code == 201
    fid = created.json()["feedback_id"]
    path = f"/api/admin/feedback/{fid}"
    assert _decision(api, headers, path, "triaged", "受理", "teacher").status_code == 403
    assert _decision(api, headers, path, "resolved", "跳过受理").status_code == 409
    assert _decision(api, headers, path, "triaged", "核对原稿").status_code == 200
    item = api.get("/api/admin/feedback", headers=headers["admin"]).json()["items"][0]
    assert item["triaged_by"] == "u_admin" and item["triaged_at"]
    assert item["status"] == "triaged"
    assert item["kind"] == "platform_content"
    assert api.get("/api/admin/overview", headers=headers["admin"]).json()["moderation"]["open_feedback"] == 1
    assert _decision(api, headers, path, "resolved", "  ").status_code == 422
    assert _decision(api, headers, path, "resolved", " 已补全 ").status_code == 200
    assert _decision(api, headers, path, "rejected", "重复操作").status_code == 409
    item = api.get("/api/feedback/mine", headers=student).json()["items"][0]
    assert (item["status"], item["resolution_note"]) == ("resolved", "已补全")
    events = db.scalars(select(AuditEvent).where(AuditEvent.target_id == fid)).all()
    assert sorted(e.action for e in events) == ["feedback.resolved", "feedback.submit", "feedback.triaged"]


def test_feedback_audit_failure_rolls_back_submission(api, headers, db, monkeypatch):
    def unavailable(*args, **kwargs):
        raise RuntimeError("测试审计失败")

    monkeypatch.setattr("app.api.v1.feedback.record_audit", unavailable)
    with pytest.raises(RuntimeError, match="测试审计失败"):
        api.post("/api/feedback", headers=headers["student"], json={"reason_text": "演示文档错误"})
    assert api.get("/api/feedback/mine", headers=headers["student"]).json()["items"] == []
    assert db.query(AuditEvent).count() == 0


def test_upgrade_preserves_old_records(db, seeded):
    """仅在 pytest 刚创建的专用测试表上模拟升级前结构。"""
    assert db.scalar(text("SELECT DATABASE()")) == "campus_platform_test"
    _case(db)
    db.add(Report(id="old-report", reporter_id="u_student", target_type="resource",
                  target_id="note1", reason="历史举报"))
    db.add(Appeal(id="old-appeal", case_id="case1", appellant_id="u_student", reason="历史申诉"))
    db.commit()
    for table in ("reports", "appeals"):
        db.execute(text(f"ALTER TABLE {table} DROP COLUMN reviewed_by, "
                        "DROP COLUMN reviewed_at, DROP COLUMN resolution_note"))
    assert set(ensure_columns(db)) == {
        f"{table}.{field}" for table in ("reports", "appeals")
        for field in ("reviewed_by", "reviewed_at", "resolution_note")
    }
    assert ensure_columns(db) == []
    assert db.get(Report, "old-report").reason == "历史举报"
    assert db.get(Appeal, "old-appeal").reason == "历史申诉"


@pytest.mark.parametrize("path,data", [
    ("/api/feedback", {"reason_text": "   "}),
    ("/api/reports", {"target_type": "resource", "target_id": "note1", "reason": "  短  "}),
    ("/api/moderation/cases/case1/appeal", {"reason": "      "}),
])
def test_trim_before_validation(api, headers, db, path, data):
    _case(db)
    assert api.post(path, json=data, headers=headers["student"]).status_code == 422
    assert db.query(AuditEvent).count() == 0


def test_report_title_and_resolution_survive_closure(api, headers, db):
    _note(db)
    _note(db, "note2")
    h = headers["teacher"]
    data = {"target_type": "resource", "target_reference": "电路基础实验", "reason": "文档内容存在错误"}
    assert api.post("/api/reports", headers=h, json=data).status_code == 409
    db.get(Resource, "note2").visibility = "private"
    db.commit()
    created = api.post("/api/reports", headers=h, json=data)
    assert created.status_code == 201
    rid = created.json()["report_id"]
    path = f"/api/admin/reports/{rid}"
    assert api.get("/api/reports/mine", headers=headers["student"]).json()["items"] == []
    assert _decision(api, headers, path, "reviewing", "受理", "student").status_code == 403
    assert _decision(api, headers, path, "reviewing", "查阅中").status_code == 200
    assert api.post("/api/reports", headers=h, json=data).status_code == 409
    assert _decision(api, headers, path, "resolved", "  ").status_code == 422
    assert _decision(api, headers, path, "resolved", "核实后已更正").status_code == 200
    assert _decision(api, headers, path, "closed", "归档").status_code == 200
    assert _decision(api, headers, path, "reviewing", "重开").status_code == 409
    item = api.get("/api/reports/mine", headers=h).json()["items"][0]
    assert item["target_id"] == "note1" and item["status"] == "closed"
    assert item["resolution_note"] == "核实后已更正"
    assert db.get(Report, rid).reviewed_by == "u_admin"
    events = db.query(AuditEvent).filter_by(case_no=rid).all()
    assert len(events) == 4 and any(e.reason == "归档" for e in events)


def test_member_report_and_concurrent_duplicate(api, headers, db):
    db.add(ForumGroup(id="group1", name="实验小组", visibility="members"))
    db.flush()
    db.add(ForumPost(id="post1", group_id="group1", title="实验讨论"))
    db.add(ForumGroupMember(id="m1", group_id="group1", user_id="u_student"))
    db.commit()
    payload = {"target_type": "forum_post", "target_id": "post1", "reason": "存在错误信息请核实"}
    assert api.post("/api/reports", json=payload, headers=headers["teacher"]).status_code == 404

    def submit(_):
        return api.post("/api/reports", json=payload, headers=headers["student"]).status_code

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(submit, range(2))) == [201, 409]
    assert db.query(Report).count() == 1
    assert db.query(AuditEvent).filter_by(action="report.submit").count() == 1


@pytest.mark.parametrize("decision,expected", [
    ("appeal_accepted", "pending_human_review"), ("appeal_rejected", "appeal_rejected"),
])
def test_appeal_decision_and_re_review(api, headers, db, decision, expected):
    _case(db)
    path = "/api/moderation/cases/case1/appeal"
    data = {"reason": "材料已获得授权"}
    assert api.post(path, headers=headers["teacher"], json=data).status_code == 403
    r = api.post(path, headers=headers["student"], json=data)
    assert r.status_code == 201
    aid = r.json()["appeal_id"]
    assert api.post(path, headers=headers["student"], json=data).status_code == 409
    assert api.get("/api/moderation/appeals/mine", headers=headers["teacher"]).json()["items"] == []
    assert api.get("/api/admin/appeals", headers=headers["admin"]).json()["items"][0]["appeal_id"] == aid
    review = f"/api/admin/appeals/{aid}"
    assert _decision(api, headers, review, decision, "复核", "teacher").status_code == 403
    assert _decision(api, headers, review, decision, "  ").status_code == 422
    assert _decision(api, headers, review, decision, "复核说明").status_code == 200
    assert _decision(api, headers, review, decision, "重新处置").status_code == 409
    case = api.get("/api/moderation/cases/mine", headers=headers["student"]).json()["items"][0]
    appeal = api.get("/api/moderation/appeals/mine", headers=headers["student"]).json()["items"][0]
    assert case["status"] == expected
    assert (appeal["status"], appeal["resolution_note"]) == (decision, "复核说明")
    assert db.get(Appeal, aid).reviewed_by == "u_admin"
    assert db.get(Resource, "note1").status == "removed"
    assert db.query(AuditEvent).filter_by(case_no="case1").count() == 2
    db.rollback()
    if decision == "appeal_accepted":
        r = api.post("/api/moderation/cases/case1/review", headers=headers["admin"],
                     json={"action": "approve", "reason": "授权属实"})
        assert r.status_code == 200
        assert db.get(Resource, "note1").status == "published"


def test_appealed_case_waits_for_decision(api, headers, db):
    _case(db, "returned_to_author")
    path = "/api/moderation/cases/case1"
    r = api.post(path + "/appeal", headers=headers["student"], json={"reason": "核实后请重新审核"})
    assert r.status_code == 201
    r = api.post(path + "/review", headers=headers["admin"], json={"action": "approve"})
    assert r.status_code == 409
    assert db.get(ModerationCase, "case1").status == "appealed"
    assert db.get(Resource, "note1").status == "removed"


def test_related_appeal_matches_resource_not_post(api, headers, db):
    _case(db)
    for kind in ("resource", "forum_post"):
        db.add(Report(id=kind, target_type=kind, target_id="note1", reason="资料内容有误"))
    db.commit()
    submitted = api.post("/api/moderation/cases/case1/appeal", headers=headers["student"],
                         json={"reason": "相关内容已授权"})
    assert submitted.status_code == 201
    page = api.get("/api/admin/reports", headers=headers["admin"])
    linked = {r["target_type"]: r["appeal"] for r in page.json()["items"]}
    assert linked["resource"]["appeal_id"] == submitted.json()["appeal_id"]
    assert linked["forum_post"] is None


def test_learning_activity_only_on_success(api, headers, db):
    student = headers["student"]
    goal = api.post("/api/learning/goals", headers=student, json={"title": "电路实验"}).json()
    task = {"title": "完成测量", "completion_criteria": ["记录电压"]}
    draft = {"stages": [{"title": "练习", "tasks": [task]}]}
    saved = api.post("/api/learning/plans/confirm", headers=student,
                     json={"goal_id": goal["id"], "draft": draft})
    assert saved.status_code == 201
    plan_path = "/api/learning/plans/" + saved.json()["plan_id"]
    tid = api.get(plan_path, headers=student).json()["stages"][0]["tasks"][0]["task_id"]
    path = f"/api/learning/tasks/{tid}/status"
    assert api.post(path, headers=student, json={"status": "completed"}).status_code == 422
    start = {"status": "in_progress"}
    assert api.post(path, headers=headers["teacher"], json=start).status_code == 422
    def start_task(_):
        return api.post(path, headers=student, json=start).status_code

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(start_task, range(2))) == [200, 422]
    assert api.post(path, headers=student, json={"status": "completed"}).status_code == 200
    activities = api.get("/api/learning/activities", headers=student).json()
    assert len(activities) == db.query(LearningActivity).count() == 2
    assert all(a["task_id"] == tid and a["activity_type"] == "task_status_changed" for a in activities)
    assert {(a["detail"]["from"], a["detail"]["to"]) for a in activities} == {
        ("pending", "in_progress"), ("in_progress", "completed")
    }
    assert api.get("/api/learning/activities", headers=headers["teacher"]).json() == []
    assert api.get("/api/learning/evidence", headers=student).json() == []
