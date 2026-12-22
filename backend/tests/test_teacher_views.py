"""教师端读接口与动作接口的语义断言。

教师端 6 个页面里，此前只有审核任务页接了后端，其余 5 个
（工作台 / 小组 / 审核总览 / 授权 / 内容管理）读的是前端静态数据 ——
服务器上没有任何对应记录，教师端的数据只活在浏览器内存里。

这里断言三件事：
  1. 读接口真的读库里的数据（而不是又一份静态示例）
  2. 动作接口真的落库并留下审计痕迹
  3. 权限边界守得住（学生进不来、越权的小组进不去）
"""

from __future__ import annotations

import json
from datetime import datetime

from app.models.audit import AuditEvent
from app.models.resources import ForumGroup, Resource
from app.models.teacher_ops import (
    ForumJoinRequest,
    ResourceCaseAuthorization,
    TeacherNotice,
    TeacherQuestion,
)


def _login(client, seeded, role="teacher") -> dict:
    r = client.post(
        "/api/auth/login",
        json={"account": role, "password": seeded["password"]},
    )
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _seed_teacher_data(db) -> None:
    """种一份教师端数据。

    字段与 src/data/teacher.js 同形 —— 前端的种子长什么样，
    后端就存什么样，这样前端改成读后端时模板一行都不用改。
    """
    now = datetime.now()
    db.add(
        ForumGroup(
            id="TG-TEST",
            name="测试小组",
            description="小组描述",
            goal="小组目标",
            tags=json.dumps(["测试"], ensure_ascii=False),
            icon="i-users",
            scope_text="面向测试年级",
            creator_id="u_teacher",
            join_policy="approve",
            visibility="campus",
            status="active",
            channels=json.dumps(
                [{"key": "notice", "enabled": True, "count": 2}], ensure_ascii=False
            ),
            rules=json.dumps(["提问贴出复现步骤"], ensure_ascii=False),
            member_count=10,
            created_at=now,
            updated_at=now,
        )
    )
    db.add(
        ForumJoinRequest(
            id="JR-TEST",
            applicant_id="u_student",
            group_id="TG-TEST",
            applicant_name="李同学",
            reason="想跟着做项目",
            status="pending",
            created_at=now,
        )
    )
    db.add(
        TeacherNotice(
            id="NT-TEST",
            title="测试通知",
            publisher="教务处",
            publisher_unit="教务处",
            body="通知正文",
            importance="high",
            visibility="campus",
            pinned=True,
            state="published",
            changes=json.dumps([{"time": "2026-11-08 09:20", "action": "发布"}], ensure_ascii=False),
            published_at=now,
            created_at=now,
        )
    )
    db.add(
        TeacherQuestion(
            id="Q-TEST",
            group_id="TG-TEST",
            kind="小组提问",
            title="串口偶发丢帧怎么办",
            body="波特率 115200 时丢包",
            asker_name="李同学",
            group_title="测试小组",
            priority="high",
            status="pending",
            created_at=now,
        )
    )
    db.add(
        Resource(
            id="res_teacher_probe",
            resource_type="platform_note",
            title="教师发布的公告",
            summary="公告摘要",
            status="published",
            visibility="campus",
            license_code="all_rights_reserved",
            author_id="u_teacher",
            created_by="u_teacher",
            created_at=now,
        )
    )
    db.commit()


# ══════════════════════════════════════════════════════════════
# ① 读接口
# ══════════════════════════════════════════════════════════════
def test_groups_endpoint_returns_db_groups(client, db, seeded):
    """小组接口要返回库里的数据。"""
    _seed_teacher_data(db)
    r = client.get("/api/teacher/groups", headers=_login(client, seeded, "teacher"))
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    ids = [g["id"] for g in items]
    assert "TG-TEST" in ids, f"库里的测试小组没出现在接口结果里：{ids}"

    g = next(x for x in items if x["id"] == "TG-TEST")
    # 形状必须与前端种子同名 —— 否则前端模板全要改
    assert g["title"] == "测试小组"
    assert g["joinMode"] == "approve"
    assert g["goal"] == "小组目标"
    assert g["tags"] == ["测试"]
    assert g["scope"] == "面向测试年级"
    assert g["members"] == 10
    assert g["channels"][0]["key"] == "notice"
    assert g["rules"] == ["提问贴出复现步骤"]
    # 待处理申请数
    assert g["pending"] == 1, f"待处理申请数应为 1，实际 {g['pending']}"


def test_notices_endpoint_returns_db_notices(client, db, seeded):
    """通知接口：changes 要是数组（库里存的是 JSON 文本）。

    用**管理员**账号调 —— 校级通知属于学校正式发布内容（§6.5），
    只有 `content_admin` 能力位（或管理员）能看。普通教师看那条另有一条断言。
    """
    _seed_teacher_data(db)
    r = client.get("/api/teacher/notices", headers=_login(client, seeded, "admin"))
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    n = next(x for x in items if x["id"] == "NT-TEST")
    assert n["title"] == "测试通知"
    assert n["importance"] == "high"
    assert n["pinned"] is True
    assert isinstance(n["changes"], list), f"changes 应为数组，实际 {type(n['changes'])}"
    assert n["changes"][0]["action"] == "发布"


def test_teacher_without_content_admin_cannot_read_notices(client, db, seeded):
    """普通教师读不到校级通知。

    早前这个接口只校验「是不是教师」—— 于是普通教师能拉到校级通知，
    而同一个页面对他明明显示着「你没有校级内容管理权限」。
    界面拦住了、接口没拦住，那条路是通的。
    """
    _seed_teacher_data(db)
    r = client.get("/api/teacher/notices", headers=_login(client, seeded, "teacher"))
    assert r.status_code == 403, f"普通教师读校级通知应被拒，实际 {r.status_code}"


def test_questions_endpoint_returns_db_questions(client, db, seeded):
    """提问接口。"""
    _seed_teacher_data(db)
    r = client.get("/api/teacher/questions", headers=_login(client, seeded, "teacher"))
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    q = next(x for x in items if x["id"] == "Q-TEST")
    assert q["title"] == "串口偶发丢帧怎么办"
    assert q["from"] == "李同学"
    assert q["priority"] == "high"
    assert q["status"] == "pending"


def test_content_endpoint_returns_only_own_content(client, db, seeded):
    """教师只看自己发布的内容（除非有 content_admin）。"""
    _seed_teacher_data(db)
    r = client.get("/api/teacher/content", headers=_login(client, seeded, "teacher"))
    assert r.status_code == 200, r.text
    ids = [x["id"] for x in r.json()["items"]]
    assert "res_teacher_probe" in ids

    db.add(
        Resource(
            id="res_other_probe",
            resource_type="platform_note",
            title="别人的内容",
            status="published",
            visibility="campus",
            license_code="all_rights_reserved",
            author_id="u_student",
            created_by="u_student",
            created_at=datetime.now(),
        )
    )
    db.commit()
    r2 = client.get("/api/teacher/content", headers=_login(client, seeded, "teacher"))
    ids2 = [x["id"] for x in r2.json()["items"]]
    assert "res_other_probe" not in ids2, "教师不该看到别人的内容"


def test_overview_counts_real_data(client, db, seeded):
    """概览的数字要来自库里。"""
    _seed_teacher_data(db)
    r = client.get("/api/teacher/overview", headers=_login(client, seeded, "teacher"))
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["pending_requests"] >= 1, "待处理申请数没算上"
    assert data["open_questions"] >= 1, "待回复提问数没算上"
    assert data["published_content"] >= 1


# ══════════════════════════════════════════════════════════════
# ② 动作接口
# ══════════════════════════════════════════════════════════════
def test_handle_join_request_approves_and_writes_audit(client, db, seeded):
    """批准加入申请：状态变、成员数加、审计留痕。"""
    _seed_teacher_data(db)
    before = db.query(AuditEvent).count()

    r = client.post(
        "/api/teacher/groups/TG-TEST/requests/JR-TEST/handle",
        headers=_login(client, seeded, "teacher"),
        json={"approved": True, "reason": "已完成上一学期传感器课。"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "approved"

    req = db.get(ForumJoinRequest, "JR-TEST")
    assert req.status == "approved"
    assert req.handled_by == "u_teacher"
    assert req.handled_at is not None

    group = db.get(ForumGroup, "TG-TEST")
    assert group.member_count == 11, f"成员数没加，实际 {group.member_count}"

    assert db.query(AuditEvent).count() == before + 1
    event = (
        db.query(AuditEvent)
        .filter(AuditEvent.action == "group.join_request_handle")
        .first()
    )
    assert event is not None, "处理申请没有写审计"
    assert "李同学" in (event.result or "")


def test_handle_join_request_rejects(client, db, seeded):
    """拒绝申请：成员数不变。"""
    _seed_teacher_data(db)
    r = client.post(
        "/api/teacher/groups/TG-TEST/requests/JR-TEST/handle",
        headers=_login(client, seeded, "teacher"),
        json={"approved": False, "reason": "本期名额已满。"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "rejected"
    assert db.get(ForumJoinRequest, "JR-TEST").status == "rejected"
    assert db.get(ForumGroup, "TG-TEST").member_count == 10, "拒绝不该加成员数"


def test_cannot_handle_already_handled_request(client, db, seeded):
    """已处理的申请不能再处理一次。"""
    _seed_teacher_data(db)
    db.get(ForumJoinRequest, "JR-TEST").status = "approved"
    db.commit()
    r = client.post(
        "/api/teacher/groups/TG-TEST/requests/JR-TEST/handle",
        headers=_login(client, seeded, "teacher"),
        json={"approved": True},
    )
    assert r.status_code == 409, f"重复处理应被拒，实际 {r.status_code}"


def test_reply_question_updates_status(client, db, seeded):
    """回复提问：状态变 replied，内容留下。"""
    _seed_teacher_data(db)
    r = client.post(
        "/api/teacher/questions/Q-TEST/reply",
        headers=_login(client, seeded, "teacher"),
        json={"reply": "先降低波特率观察误码率。"},
    )
    assert r.status_code == 200, r.text
    q = db.get(TeacherQuestion, "Q-TEST")
    assert q.status == "replied"
    assert "波特率" in q.answer
    assert q.answered_at is not None


def test_remind_authorization_writes_audit_but_does_not_confirm(client, db, seeded):
    """提醒学生确认 —— **只提醒，不代确认**（§6.3.3）。

    这是本条断言最要紧的地方：教师替学生确认展示范围，
    等于教师替学生决定公开什么，那不是授权而是代办。
    """
    db.add(
        Resource(
            id="res_case_probe",
            resource_type="project_case",
            title="测试案例",
            status="published",
            visibility="campus",
            license_code="all_rights_reserved",
            author_id="u_student",
            created_by="u_student",
            created_at=datetime.now(),
        )
    )
    db.add(
        ResourceCaseAuthorization(
            id="CA-TEST",
            requested_by="u_teacher",
            case_id="res_case_probe",
            case_title="测试案例",
            student_id="u_student",
            sections=json.dumps({"intro": True}, ensure_ascii=False),
            state="pending",
            updated_at=datetime.now(),
        )
    )
    db.commit()

    before = db.query(AuditEvent).count()
    r = client.post(
        "/api/teacher/authorizations/CA-TEST/remind",
        headers=_login(client, seeded, "teacher"),
        json={"note": "请尽快确认展示范围。"},
    )
    assert r.status_code == 200, r.text

    a = db.get(ResourceCaseAuthorization, "CA-TEST")
    assert a.state == "pending", "提醒动作不该改变确认状态"
    assert a.confirmed_at is None

    assert db.query(AuditEvent).count() == before + 1
    event = (
        db.query(AuditEvent)
        .filter(AuditEvent.action == "case.authorization_remind")
        .first()
    )
    assert event is not None, "提醒没有写审计"


# ══════════════════════════════════════════════════════════════
# ③ 权限边界
# ══════════════════════════════════════════════════════════════
def test_student_cannot_access_teacher_endpoints(client, db, seeded):
    """学生不能进教师端。"""
    _seed_teacher_data(db)
    for path in (
        "/api/teacher/groups",
        "/api/teacher/notices",
        "/api/teacher/questions",
        "/api/teacher/authorizations",
        "/api/teacher/content",
        "/api/teacher/overview",
    ):
        r = client.get(path, headers=_login(client, seeded, "student"))
        assert r.status_code == 403, f"{path} 对学生应被拒，实际 {r.status_code}"


def test_unauthenticated_cannot_access_teacher_endpoints(client, db, seeded):
    """未登录不能进教师端。"""
    r = client.get("/api/teacher/groups")
    assert r.status_code == 401, f"未登录应被拒，实际 {r.status_code}"


def test_teacher_cannot_handle_other_group_request(client, db, seeded):
    """教师不能处理别人创建的小组的申请。

    §6.2 末尾的硬约束：「教师不得通过小组管理功能读取其他小组的私密内容」。
    """
    _seed_teacher_data(db)
    db.add(
        ForumGroup(
            id="TG-OTHER",
            name="别人的小组",
            creator_id="u_student",
            join_policy="approve",
            visibility="campus",
            status="active",
            channels="[]",
            rules="[]",
            member_count=3,
            created_at=datetime.now(),
            updated_at=datetime.now(),
        )
    )
    db.add(
        ForumJoinRequest(
            id="JR-OTHER",
            group_id="TG-OTHER",
            applicant_name="王同学",
            status="pending",
            created_at=datetime.now(),
        )
    )
    db.commit()

    r = client.get(
        "/api/teacher/groups/TG-OTHER/requests",
        headers=_login(client, seeded, "teacher"),
    )
    assert r.status_code == 403, f"越权读小组应被拒，实际 {r.status_code}"

    r2 = client.post(
        "/api/teacher/groups/TG-OTHER/requests/JR-OTHER/handle",
        headers=_login(client, seeded, "teacher"),
        json={"approved": True},
    )
    assert r2.status_code == 403, f"越权处理应被拒，实际 {r2.status_code}"
