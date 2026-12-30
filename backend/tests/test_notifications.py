"""站内通知（V1.0 M16）的语义断言。

设计书 §10.5：审核结论、入组结果、公告等要送达正确用户。
验收清单：「入组、公告、审核、申诉结果送达正确用户，重复操作不重复发，
撤权后不可继续访问」。

这组断言钉住四件事：
1. 四类结果真的「送达」了——接收人、类型、链接都对
2. 重复操作不重复发（dedupe_key）
3. 通知只属于本人（列表隔离、不能读别人的）
4. 通知不是权限后门——退组后点公告链接仍然 403
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime

from sqlalchemy import select

from app.models.moderation import Appeal, ModerationCase, Report
from app.models.notification import Notification
from app.models.resources import ForumGroup, ForumGroupMember, Resource
from app.models.teacher_ops import ForumJoinRequest
from app.services import moderation_service as mod_svc
from app.services.notification_service import notify


def _login(client, seeded, role: str = "student") -> dict:
    r = client.post(
        "/api/auth/login",
        json={"account": role, "password": seeded["password"]},
    )
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _notifications(db, user_id: str) -> list[Notification]:
    return db.execute(
        select(Notification).where(Notification.user_id == user_id)
    ).scalars().all()


def _seed_group(db, group_id: str = "TG-N1") -> None:
    """一个小组：教师是 owner，学生是成员。"""
    now = datetime.now()
    db.add(
        ForumGroup(
            id=group_id,
            name="通知测试小组",
            description="",
            goal="",
            tags=json.dumps([], ensure_ascii=False),
            icon="i-users",
            scope_text="",
            creator_id="u_teacher",
            join_policy="approve",
            visibility="campus",
            status="active",
            channels=json.dumps([], ensure_ascii=False),
            rules=json.dumps([], ensure_ascii=False),
            member_count=2,
            created_at=now,
            updated_at=now,
        )
    )
    db.add(
        ForumGroupMember(
            id=f"{group_id}:u_teacher",
            group_id=group_id,
            user_id="u_teacher",
            role="owner",
            joined_at=now,
        )
    )
    db.add(
        ForumGroupMember(
            id=f"{group_id}:u_student",
            group_id=group_id,
            user_id="u_student",
            role="member",
            joined_at=now,
        )
    )
    db.commit()


# ══════════════════════════════════════════════════════════════
# ① 鉴权与列表
# ══════════════════════════════════════════════════════════════
def test_notifications_require_login(client, seeded):
    r = client.get("/api/notifications")
    assert r.status_code == 401, f"未登录应被拒，实际 {r.status_code}"


def test_list_returns_own_notifications_with_unread_count(client, db, seeded):
    first = notify(db, user_id="u_student", kind="join_request_result", title="第一条", body="")
    second = notify(db, user_id="u_student", kind="report_result", title="第二条", body="")
    # MySQL DATETIME 是秒级精度：同一秒写入的两条时间一样，排序会落到随机 id 上。
    # 这里给明确的不同时间，验证「最新在前」。
    first.created_at = datetime(2026, 1, 1, 10, 0, 0)
    second.created_at = datetime(2026, 1, 1, 10, 0, 1)
    db.commit()

    r = client.get("/api/notifications", headers=_login(client, seeded, "student"))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] == 2, f"应有 2 条，实际 {body['total']}"
    assert body["unread"] == 2, f"未读数应为 2，实际 {body['unread']}"
    titles = [x["title"] for x in body["items"]]
    assert titles == ["第二条", "第一条"], f"应最新在前，实际 {titles}"


# ══════════════════════════════════════════════════════════════
# ② 四类结果送达
# ══════════════════════════════════════════════════════════════
def test_join_request_approve_notifies_applicant(client, db, seeded):
    _seed_group(db)
    db.add(
        ForumJoinRequest(
            id="JR-N1",
            applicant_id="u_student",
            group_id="TG-N1",
            applicant_name="李同学",
            reason="想参加",
            status="pending",
            created_at=datetime.now(),
        )
    )
    db.commit()

    r = client.post(
        "/api/teacher/groups/TG-N1/requests/JR-N1/handle",
        json={"approved": True, "reason": "欢迎加入"},
        headers=_login(client, seeded, "teacher"),
    )
    assert r.status_code == 200, r.text

    rows = _notifications(db, "u_student")
    assert len(rows) == 1, f"申请人应收到 1 条通知，实际 {len(rows)}"
    n = rows[0]
    assert n.kind == "join_request_result"
    assert "已通过" in n.title
    assert n.body == "欢迎加入"
    # 批准后的通知直接定位到该小组（组内空间），拒绝仍回 /forum 查看本人结果
    assert n.link == "/forum?group=TG-N1"
    assert n.dedupe_key == "join_request:JR-N1"


def test_join_request_reject_notifies_applicant(client, db, seeded):
    _seed_group(db)
    db.add(
        ForumJoinRequest(
            id="JR-N2",
            applicant_id="u_student",
            group_id="TG-N1",
            applicant_name="李同学",
            reason="想参加",
            status="pending",
            created_at=datetime.now(),
        )
    )
    db.commit()

    r = client.post(
        "/api/teacher/groups/TG-N1/requests/JR-N2/handle",
        json={"approved": False, "reason": "人数已满"},
        headers=_login(client, seeded, "teacher"),
    )
    assert r.status_code == 200, r.text

    rows = _notifications(db, "u_student")
    assert len(rows) == 1
    assert "未通过" in rows[0].title


def test_repeat_join_handle_does_not_duplicate_notification(client, db, seeded):
    """重复操作不重复发：第二次审批被 409 挡住，也不再多发一条。"""
    _seed_group(db)
    db.add(
        ForumJoinRequest(
            id="JR-N3",
            applicant_id="u_student",
            group_id="TG-N1",
            applicant_name="李同学",
            status="pending",
            created_at=datetime.now(),
        )
    )
    db.commit()
    h = _login(client, seeded, "teacher")

    r1 = client.post(
        "/api/teacher/groups/TG-N1/requests/JR-N3/handle",
        json={"approved": True, "reason": ""},
        headers=h,
    )
    assert r1.status_code == 200, r1.text
    r2 = client.post(
        "/api/teacher/groups/TG-N1/requests/JR-N3/handle",
        json={"approved": True, "reason": ""},
        headers=h,
    )
    assert r2.status_code == 409, f"重复审批应 409，实际 {r2.status_code}"

    rows = _notifications(db, "u_student")
    assert len(rows) == 1, f"重复操作不应重复发，实际 {len(rows)} 条"


def test_group_notice_notifies_members_except_publisher(client, db, seeded):
    _seed_group(db)
    r = client.post(
        "/api/forum/groups/TG-N1/notices",
        json={"title": "本周实验安排", "body": "周三下午实验室开放"},
        headers=_login(client, seeded, "teacher"),
    )
    assert r.status_code == 201, r.text

    student_rows = _notifications(db, "u_student")
    assert len(student_rows) == 1, f"成员应收到公告通知，实际 {len(student_rows)} 条"
    n = student_rows[0]
    assert n.kind == "group_notice"
    # 写入不再复制组名/标题/正文；通知只保存通用事件与引用
    assert n.title == "小组发布了新公告"
    assert n.body == ""
    assert n.ref_type == "teacher_notice"
    assert n.ref_id == r.json()["id"]

    # 列表输出：通用事件 + 受控目标，成员当前可见时才给直达路径
    listed = client.get("/api/notifications", headers=_login(client, seeded, "student"))
    assert listed.status_code == 200
    item = listed.json()["items"][0]
    assert item["title"] == "小组发布了新公告"
    assert item["body"] == ""
    assert "本周实验安排" not in listed.text and "周三下午实验室开放" not in listed.text
    assert item["target"]["available"] is True
    assert item["target"]["path"] == f"/forum?group=TG-N1&notice={r.json()['id']}"

    teacher_rows = _notifications(db, "u_teacher")
    assert teacher_rows == [], "发布者自己不该收到自己的公告通知"

    admin_rows = _notifications(db, "u_admin")
    assert admin_rows == [], "非成员不该收到小组公告通知"


def test_moderation_result_notifies_author(db, seeded):
    """审核通过 → 内容作者收到通知。"""
    now = datetime.now()
    rid = f"res_{uuid.uuid4().hex[:12]}"
    db.add(
        Resource(
            id=rid,
            resource_type="platform_note",
            title="串口调试笔记",
            summary="摘要",
            status="pending_review",
            visibility="campus",
            license_code="all_rights_reserved",
            source_type="student",
            author_id="u_student",
            created_by="u_student",
            version=1,
            created_at=now,
            updated_at=now,
        )
    )
    cid = f"MOD-{uuid.uuid4().hex[:10].upper()}"
    db.add(
        ModerationCase(
            id=cid,
            content_type="platform_note",
            content_id=rid,
            content_version=1,
            snapshot=json.dumps({"title": "串口调试笔记", "body": "正文"}, ensure_ascii=False),
            submitter_id="u_student",
            status="pending_human_review",
            created_at=now,
            updated_at=now,
        )
    )
    db.commit()

    case = db.get(ModerationCase, cid)
    mod_svc.apply_review_action(
        db,
        case=case,
        actor_id="u_admin",
        actor_type="admin",
        action="approve",
        reason="内容完整",
    )

    rows = _notifications(db, "u_student")
    assert len(rows) == 1, f"作者应收到审核结果通知，实际 {len(rows)} 条"
    n = rows[0]
    assert n.kind == "moderation_result"
    assert "通过" in n.title
    assert n.link == "/notes", f"platform_note 的链接应去 /notes，实际 {n.link}"
    assert n.ref_id == rid


def test_appeal_result_notifies_appellant(client, db, seeded):
    now = datetime.now()
    rid = f"res_{uuid.uuid4().hex[:12]}"
    db.add(
        Resource(
            id=rid,
            resource_type="platform_note",
            title="被拒的笔记",
            summary="",
            status="removed",
            visibility="campus",
            license_code="all_rights_reserved",
            author_id="u_student",
            created_by="u_student",
            version=1,
            created_at=now,
            updated_at=now,
        )
    )
    cid = f"MOD-{uuid.uuid4().hex[:10].upper()}"
    db.add(
        ModerationCase(
            id=cid,
            content_type="platform_note",
            content_id=rid,
            content_version=1,
            snapshot=json.dumps({}, ensure_ascii=False),
            submitter_id="u_student",
            status="appealed",
            created_at=now,
            updated_at=now,
        )
    )
    db.flush()  # 申诉外键指向案件：先让案件落库再插申诉
    db.add(
        Appeal(
            id="AP-N1",
            case_id=cid,
            appellant_id="u_student",
            reason="我认为判断有误",
            status="submitted",
            created_at=now,
        )
    )
    db.commit()

    r = client.patch(
        "/api/admin/appeals/AP-N1",
        json={"status": "appeal_accepted", "resolution_note": "重新复核后维持"},
        headers=_login(client, seeded, "admin"),
    )
    assert r.status_code == 200, r.text

    rows = _notifications(db, "u_student")
    assert len(rows) == 1, f"申诉人应收到申诉结果通知，实际 {len(rows)} 条"
    n = rows[0]
    assert n.kind == "appeal_result"
    assert "受理" in n.title
    assert n.body == "重新复核后维持"


def test_report_result_notifies_reporter_on_conclusion(client, db, seeded):
    now = datetime.now()
    db.add(
        Report(
            id="RP-N1",
            reporter_id="u_student",
            target_type="resource",
            target_id="res_probe",
            reason="内容有误",
            status="submitted",
            created_at=now,
        )
    )
    db.commit()
    h = _login(client, seeded, "admin")

    # 中间态 reviewing 不算「结果」—— 不发通知
    r1 = client.patch(
        "/api/admin/reports/RP-N1",
        json={"status": "reviewing", "resolution_note": ""},
        headers=h,
    )
    assert r1.status_code == 200, r1.text
    assert _notifications(db, "u_student") == [], " reviewing 中间态不该发结果通知"

    # 结论：成立
    r2 = client.patch(
        "/api/admin/reports/RP-N1",
        json={"status": "resolved", "resolution_note": "已核实并处理"},
        headers=h,
    )
    assert r2.status_code == 200, r2.text
    rows = _notifications(db, "u_student")
    assert len(rows) == 1, f"举报人应收到结果通知，实际 {len(rows)} 条"
    n = rows[0]
    assert n.kind == "report_result"
    assert "已处理" in n.title
    assert n.body == "已核实并处理"

    # 结案（closed）不再发
    r3 = client.patch(
        "/api/admin/reports/RP-N1",
        json={"status": "closed", "resolution_note": ""},
        headers=h,
    )
    assert r3.status_code == 200, r3.text
    assert len(_notifications(db, "u_student")) == 1, "结案不该再发一条通知"


# ══════════════════════════════════════════════════════════════
# ③ 去重
# ══════════════════════════════════════════════════════════════
def test_notify_dedupe_returns_none_and_writes_once(db, seeded):
    a = notify(
        db, user_id="u_student", kind="group_notice", title="同一条",
        dedupe_key="notice:XX",
    )
    db.commit()
    b = notify(
        db, user_id="u_student", kind="group_notice", title="同一条",
        dedupe_key="notice:XX",
    )
    assert a is not None and b is None, "相同 dedupe_key 第二次应返回 None"
    rows = _notifications(db, "u_student")
    assert len(rows) == 1, f"应只有 1 条，实际 {len(rows)}"


def test_notify_without_user_is_noop(db, seeded):
    assert notify(db, user_id=None, kind="group_notice", title="x") is None
    assert notify(db, user_id="", kind="group_notice", title="x") is None


# ══════════════════════════════════════════════════════════════
# ④ 隔离与已读
# ══════════════════════════════════════════════════════════════
def test_notifications_are_isolated_between_users(client, db, seeded):
    notify(db, user_id="u_student", kind="group_notice", title="给学生的", body="")
    db.commit()
    nid = _notifications(db, "u_student")[0].id

    # 教师看不到学生的通知
    r = client.get("/api/notifications", headers=_login(client, seeded, "teacher"))
    assert r.status_code == 200
    assert all(x["id"] != nid for x in r.json()["items"]), "别人不该看到我的通知"

    # 教师也不能把学生的通知标成已读
    r2 = client.post(
        f"/api/notifications/{nid}/read", headers=_login(client, seeded, "teacher")
    )
    assert r2.status_code == 404, f"别人的通知应 404，实际 {r2.status_code}"
    assert _notifications(db, "u_student")[0].read_at is None


def test_mark_read_and_unread_count_persist(client, db, seeded):
    notify(db, user_id="u_student", kind="group_notice", title="A", body="", dedupe_key="a")
    notify(db, user_id="u_student", kind="group_notice", title="B", body="", dedupe_key="b")
    db.commit()
    h = _login(client, seeded, "student")

    r = client.get("/api/notifications", headers=h)
    assert r.json()["unread"] == 2
    first_id = r.json()["items"][0]["id"]

    r2 = client.post(f"/api/notifications/{first_id}/read", headers=h)
    assert r2.status_code == 200, r2.text
    assert r2.json()["read"] is True

    r3 = client.get("/api/notifications", headers=h)
    assert r3.json()["unread"] == 1, f"已读后未读数应 1，实际 {r3.json()['unread']}"
    item = next(x for x in r3.json()["items"] if x["id"] == first_id)
    assert item["read"] is True

    # 换一个会话：已读状态仍在（跨会话持久化）
    r4 = client.get("/api/notifications", headers=_login(client, seeded, "student"))
    assert r4.json()["unread"] == 1

    r5 = client.post("/api/notifications/read-all", headers=h)
    assert r5.status_code == 200
    r6 = client.get("/api/notifications", headers=h)
    assert r6.json()["unread"] == 0, "全部已读后未读数应为 0"


# ══════════════════════════════════════════════════════════════
# ⑤ 通知不是权限后门：退组后仍被权限挡住
# ══════════════════════════════════════════════════════════════
def test_leaving_group_revokes_notice_access_even_with_notification(client, db, seeded):
    """收到组公告通知 → 退组 → 再访问公告仍 403（通知只是提示，不是权限）。"""
    _seed_group(db)
    h_teacher = _login(client, seeded, "teacher")
    r = client.post(
        "/api/forum/groups/TG-N1/notices",
        json={"title": "退组后不可见", "body": "内部公告"},
        headers=h_teacher,
    )
    assert r.status_code == 201, r.text

    h_student = _login(client, seeded, "student")
    # 通知在 → 公告可看
    assert (
        client.get("/api/forum/groups/TG-N1/notices", headers=h_student).status_code
        == 200
    )

    # 学生退组
    q = client.delete("/api/forum/groups/TG-N1/members/me", headers=h_student)
    assert q.status_code == 200, q.text

    # 通知还在用户的收件箱里（历史记录），但公告本身已经无权访问
    assert len(_notifications(db, "u_student")) == 1
    g = client.get("/api/forum/groups/TG-N1/notices", headers=h_student)
    assert g.status_code == 403, f"退组后不应能看公告，实际 {g.status_code}"

    # 收件箱列表也不能再返回受限标题/正文；target 标为不可查看
    listed = client.get("/api/notifications", headers=h_student)
    assert listed.status_code == 200
    assert "退组后不可见" not in listed.text and "内部公告" not in listed.text
    item = listed.json()["items"][0]
    assert item["title"] == "小组发布了新公告" and item["body"] == ""
    assert item["target"]["available"] is False
    assert "不可查看" in item["target"]["message"]

def test_old_group_notice_copy_is_sanitized_in_list(client, db, seeded):
    """历史副本（已存了组名/正文）在列表输出时也必须脱敏。"""
    _seed_group(db)
    h_teacher = _login(client, seeded, "teacher")
    r = client.post(
        "/api/forum/groups/TG-N1/notices",
        json={"title": "旧通知敏感标题", "body": "旧通知敏感正文"},
        headers=h_teacher,
    )
    assert r.status_code == 201
    # 模拟旧版本写入的通知副本
    notify(
        db,
        user_id="u_student",
        kind="group_notice",
        title="「通知测试小组」发布公告：旧通知敏感标题",
        body="旧通知敏感正文",
        link="/forum",
        ref_type="teacher_notice",
        ref_id=r.json()["id"],
        dedupe_key="legacy_group_notice",
    )
    db.commit()
    listed = client.get("/api/notifications", headers=_login(client, seeded, "student"))
    assert listed.status_code == 200
    assert "通知测试小组" not in listed.text
    assert "旧通知敏感标题" not in listed.text and "旧通知敏感正文" not in listed.text
    target = [i for i in listed.json()["items"] if i["ref_id"] == r.json()["id"]][0]["target"]
    assert target["available"] is True
    assert target["path"].startswith("/forum?group=TG-N1&notice=")
