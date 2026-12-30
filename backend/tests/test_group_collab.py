"""同学协作（批次 2）：学生组长自行审批、我的小组、暂停申请与负责人交接。

背景：建组时任何登录用户都会拿到本组 `group_owner`，但入组审批此前只有
教师端 `/api/teacher/groups/.../handle` 一条路，且要求教师身份 ——
学生建的「申请加入」小组永远停在等待审批，只能找老师代办。

这里覆盖 T04 / T05：
  - 学生组长不依赖教师工作台就能处理本组申请，重复点击不重复入组/通知；
  - 其他组负责人、普通成员、申请人本人都不能查看或处理别组的申请；
  - 「我的小组」按关系独立查询，发现列表排到第 100 名以后也能找到；
  - 暂停接收新申请不影响存量申请处理；
  - 负责人不带着待办消失：不能直接退出，必须移交给其他成员。
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import func, select

from app.core.config import get_settings
from app.models.audit import AuditEvent
from app.models.notification import Notification
from app.models.resources import ForumGroup, ForumGroupMember
from app.models.teacher_ops import ForumJoinRequest
from app.models.users import User, UserCapability, UserRole
from app.services.auth_service import hash_password


# ══════════════════════════════════════════════════════════════
# 辅助
# ══════════════════════════════════════════════════════════════
def _login(client, seeded, role: str = "student") -> dict:
    r = client.post(
        "/api/auth/login",
        json={"account": role, "password": seeded["password"]},
    )
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _add_student(db, uid: str, name: str) -> None:
    """加一个额外学生账号（seeded 只有 student / teacher / admin）。"""
    db.add(
        User(
            id=uid,
            display_name=name,
            email=f"{uid}@campus.test",
            password_hash=hash_password("demo-pass-2026"),
            status="active",
        )
    )
    db.flush()
    db.add(UserRole(user_id=uid, role_id="role_student"))
    db.commit()


def _login_as(client, name: str) -> dict:
    r = client.post(
        "/api/auth/login",
        json={"account": name, "password": "demo-pass-2026"},
    )
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _create_group(client, headers, **overrides) -> str:
    payload = {
        "title": "同学协作测试组",
        "description": "用于验证入组审批",
        "join_policy": "approve",
        "visibility": "campus",
    }
    payload.update(overrides)
    r = client.post("/api/forum/groups", headers=headers, json=payload)
    assert r.status_code == 200, r.text
    return r.json()["group_id"]


def _apply(client, headers, gid: str, reason: str = "想一起复习") -> dict:
    return client.post(
        f"/api/forum/groups/{gid}/members", headers=headers, json={"reason": reason}
    )


def _handle(client, headers, gid: str, rid: str, approved: bool = True, reason: str = ""):
    return client.post(
        f"/api/forum/groups/{gid}/requests/{rid}/handle",
        headers=headers,
        json={"approved": approved, "reason": reason},
    )


def _notifications(db, user_id: str) -> list[Notification]:
    db.expire_all()
    return list(
        db.execute(
            select(Notification).where(Notification.user_id == user_id)
        ).scalars().all()
    )


# ══════════════════════════════════════════════════════════════
# T04：学生组长自己审批
# ══════════════════════════════════════════════════════════════
def test_student_owner_approves_request_without_teacher(client, db, seeded):
    """普通学生建审批组 → 另一学生申请 → 组长本人批准（无需教师代办）。"""
    _add_student(db, "u_student2", "student2")
    owner = _login(client, seeded, "student")
    applicant = _login_as(client, "student2")
    gid = _create_group(client, owner, title="高数复习组")

    applied = _apply(client, applicant, gid)
    assert applied.status_code == 200 and applied.json()["status"] == "pending", applied.text
    rid = applied.json()["request_id"]

    listed = client.get(f"/api/forum/groups/{gid}/requests", headers=owner)
    assert listed.status_code == 200, listed.text
    items = listed.json()["items"]
    assert len(items) == 1 and items[0]["id"] == rid, items
    assert items[0]["applicant"] == "student2" and items[0]["status"] == "pending"

    handled = _handle(client, owner, gid, rid, True, "欢迎加入")
    assert handled.status_code == 200, handled.text
    assert handled.json()["status"] == "approved"
    assert handled.json()["member_count"] == 2

    db.expire_all()
    member = db.get(ForumGroupMember, f"{gid}:u_student2")
    assert member is not None and member.role == "member", "批准后应真的成为成员"
    group = db.get(ForumGroup, gid)
    assert group.member_count == 2
    rows = db.execute(
        select(func.count()).select_from(ForumGroupMember).where(ForumGroupMember.group_id == gid)
    ).scalar_one()
    assert rows == group.member_count, "人数与成员表必须一致"

    notes = _notifications(db, "u_student2")
    assert len(notes) == 1, f"申请人应收到 1 条结果通知，实际 {len(notes)}"
    assert notes[0].kind == "join_request_result"
    assert "已通过" in notes[0].title and notes[0].body == "欢迎加入"
    assert notes[0].link == f"/forum?group={gid}"

    audits = db.execute(
        select(AuditEvent).where(AuditEvent.action == "group.join_request_handle")
    ).scalars().all()
    assert len(audits) == 1 and audits[0].actor_id == "u_student"

    # 重复点击：不再入组、不再加人数、不再发第二条通知
    again = _handle(client, owner, gid, rid, True, "再点一次")
    assert again.status_code == 409, f"重复处理应返回 409，实际 {again.status_code}"
    db.expire_all()
    assert db.get(ForumGroup, gid).member_count == 2
    assert len(_notifications(db, "u_student2")) == 1

    # 普通成员看不到申请列表，也不能处理
    assert client.get(f"/api/forum/groups/{gid}/requests", headers=applicant).status_code == 403
    assert _handle(client, applicant, gid, rid, True).status_code == 403


def test_rejected_application_result_and_no_membership(client, db, seeded):
    """拒绝：不产生成员关系，申请人只收到本人的处理结果。"""
    _add_student(db, "u_student2", "student2")
    owner = _login(client, seeded, "student")
    applicant = _login_as(client, "student2")
    gid = _create_group(client, owner)
    rid = _apply(client, applicant, gid).json()["request_id"]

    rejected = _handle(client, owner, gid, rid, False, "名额已满")
    assert rejected.status_code == 200, rejected.text
    assert rejected.json()["status"] == "rejected"
    assert rejected.json()["member_count"] == 1

    db.expire_all()
    assert db.get(ForumGroupMember, f"{gid}:u_student2") is None
    notes = _notifications(db, "u_student2")
    assert len(notes) == 1 and "未通过" in notes[0].title and notes[0].body == "名额已满"
    assert notes[0].link == "/forum"

    # 被拒后仍不能读组内公告 / 申请列表
    assert client.get(f"/api/forum/groups/{gid}/notices", headers=applicant).status_code == 403
    assert client.get(f"/api/forum/groups/{gid}/requests", headers=applicant).status_code == 403


def test_other_group_owner_cannot_view_or_handle_requests(client, db, seeded):
    """其他组的负责人 / 申请人本人，都不能查看或处理不属于自己的组。"""
    _add_student(db, "u_student2", "student2")
    student = _login(client, seeded, "student")
    other = _login_as(client, "student2")

    gid_a = _create_group(client, student, title="A 组")
    gid_b = _create_group(client, other, title="B 组")
    rid_a = _apply(client, other, gid_a).json()["request_id"]
    rid_b = _apply(client, student, gid_b).json()["request_id"]

    # B 组负责人（student2）不能看/处理 A 组申请
    assert client.get(f"/api/forum/groups/{gid_a}/requests", headers=other).status_code == 403
    assert _handle(client, other, gid_a, rid_a, True).status_code == 403
    # A 组负责人（student）不能看/处理 B 组申请 —— 也不能处理自己发出的申请
    assert client.get(f"/api/forum/groups/{gid_b}/requests", headers=student).status_code == 403
    assert _handle(client, student, gid_b, rid_b, True).status_code == 403

    # 申请必须属于当前组：拿 A 组的申请号走 B 组的处理入口
    other_can = _create_group(client, other, title="B2 组")
    cross = _handle(client, other, other_can, rid_a, True)
    assert cross.status_code == 404, f"跨组申请号应 404，实际 {cross.status_code}"


# ══════════════════════════════════════════════════════════════
# T05：我的小组 / 暂停申请 / 负责人交接
# ══════════════════════════════════════════════════════════════
def test_my_groups_found_beyond_discovery_rank_100(client, db, seeded):
    """发现列表按人数排到 100 名以后的小组，仍能在「我的小组」找到。"""
    _add_student(db, "u_student2", "student2")
    student = _login(client, seeded, "student")

    # 100 个更热门的小组把发现列表（按成员数倒序 limit 100）占满
    now = datetime.now()
    for i in range(100):
        db.add(
            ForumGroup(
                id=f"fg_bulk_{i:03d}",
                name=f"热门小组 {i}",
                description="占位",
                creator_id="u_teacher",
                join_policy="approve",
                visibility="campus",
                status="active",
                channels="[]",
                rules="[]",
                member_count=50 + i,
                created_at=now,
                updated_at=now,
            )
        )
    db.commit()

    gid = _create_group(client, student, title="两人复习组", join_policy="approve")

    discover = client.get("/api/forum/groups", headers=student)
    assert discover.status_code == 200
    assert len(discover.json()["items"]) == 100
    assert gid not in [g["group_id"] for g in discover.json()["items"]], "前提：发现列表前 100 不含目标组"

    mine = client.get("/api/forum/groups/mine?relation=joined", headers=student)
    assert mine.status_code == 200, mine.text
    found = [g for g in mine.json()["items"] if g["group_id"] == gid]
    assert len(found) == 1, "我的小组应能独立查到目标组"
    assert found[0]["my_role"] == "owner" and found[0]["can_manage"] is True

    managing = client.get("/api/forum/groups/mine?relation=managing", headers=student)
    assert gid in [g["group_id"] for g in managing.json()["items"]]

    # 申请中：学生组显示等待组长处理（teacher_created=False）
    applicant = _login_as(client, "student2")
    _apply(client, applicant, gid)
    pending = client.get("/api/forum/groups/mine?relation=pending", headers=applicant)
    assert pending.status_code == 200, pending.text
    item = [g for g in pending.json()["items"] if g["group_id"] == gid][0]
    assert item["membership"] == "pending" and item["teacher_created"] is False
    assert item["can_manage"] is False

    # 教师建的审批组：申请中显示等待负责教师处理（teacher_created=True）
    teacher = _login(client, seeded, "teacher")
    tgid = _create_group(client, teacher, title="教师课程组")
    _apply(client, applicant, tgid)
    pending2 = client.get("/api/forum/groups/mine?relation=pending", headers=applicant).json()
    titem = [g for g in pending2["items"] if g["group_id"] == tgid][0]
    assert titem["teacher_created"] is True and titem["membership"] == "pending"


def test_pause_applications_blocks_new_but_keeps_existing(client, db, seeded):
    """暂停接收新申请：新申请被拒，存量申请仍可处理；恢复后重新可申请。"""
    _add_student(db, "u_student2", "student2")
    owner = _login(client, seeded, "student")
    applicant = _login_as(client, "student2")
    teacher = _login(client, seeded, "teacher")
    gid = _create_group(client, owner)
    rid = _apply(client, applicant, gid).json()["request_id"]

    # 非管理者不能暂停
    denied = client.post(
        f"/api/forum/groups/{gid}/applications-pause",
        headers=applicant, json={"paused": True},
    )
    assert denied.status_code == 403

    paused = client.post(
        f"/api/forum/groups/{gid}/applications-pause",
        headers=owner, json={"paused": True, "reason": "组长要换人"},
    )
    assert paused.status_code == 200 and paused.json()["applications_paused"] is True

    blocked = _apply(client, teacher, gid)
    assert blocked.status_code == 409 and "暂停" in blocked.text, blocked.text

    # 存量申请不受影响，仍可处理
    handled = _handle(client, owner, gid, rid, True, "ok")
    assert handled.status_code == 200, handled.text

    resumed = client.post(
        f"/api/forum/groups/{gid}/applications-pause",
        headers=owner, json={"paused": False},
    )
    assert resumed.status_code == 200 and resumed.json()["applications_paused"] is False
    again = _apply(client, teacher, gid)
    assert again.status_code == 200 and again.json()["status"] == "pending"


def test_owner_cannot_leave_and_must_hand_over(client, db, seeded):
    """唯一负责人不能带着待办退出；移交后新负责人能审批，原负责人失去管理权。"""
    _add_student(db, "u_student2", "student2")
    owner = _login(client, seeded, "student")
    successor = _login_as(client, "student2")
    teacher = _login(client, seeded, "teacher")
    gid = _create_group(client, owner)

    first = _apply(client, successor, gid).json()["request_id"]
    assert _handle(client, owner, gid, first, True).status_code == 200
    # 再来一条待处理申请（负责人带着待办）
    pending_rid = _apply(client, teacher, gid).json()["request_id"]

    leave = client.delete(f"/api/forum/groups/{gid}/members/me", headers=owner)
    assert leave.status_code == 409 and "移交" in leave.text, leave.text
    db.expire_all()
    assert db.get(ForumGroup, gid).creator_id == "u_student"

    # 不能移交给非成员
    bad = client.post(
        f"/api/forum/groups/{gid}/transfer", headers=owner, json={"user_id": "u_teacher"}
    )
    assert bad.status_code == 409, bad.text

    transferred = client.post(
        f"/api/forum/groups/{gid}/transfer", headers=owner, json={"user_id": "u_student2"}
    )
    assert transferred.status_code == 200, transferred.text
    assert transferred.json()["owner_id"] == "u_student2"

    db.expire_all()
    group = db.get(ForumGroup, gid)
    assert group.creator_id == "u_student2"
    assert db.get(ForumGroupMember, f"{gid}:u_student2").role == "owner"
    assert db.get(ForumGroupMember, f"{gid}:u_student").role == "member"

    # 原负责人失去管理权：看不了申请、处理不了；新负责人可以
    assert client.get(f"/api/forum/groups/{gid}/requests", headers=owner).status_code == 403
    assert _handle(client, owner, gid, pending_rid, True).status_code == 403
    assert client.get(f"/api/forum/groups/{gid}/requests", headers=successor).status_code == 200
    approved = _handle(client, successor, gid, pending_rid, True, "欢迎")
    assert approved.status_code == 200 and approved.json()["member_count"] == 3

    # 原负责人的管理列表里不再出现该组
    mine = client.get("/api/forum/groups/mine?relation=managing", headers=owner).json()
    assert gid not in [g["group_id"] for g in mine["items"]]
    assert any(
        a.action == "forum.group_transfer_owner"
        for a in db.execute(select(AuditEvent)).scalars().all()
    )


def test_create_group_blocks_unenterable_combination_in_production(client, db, seeded, monkeypatch):
    """试点未启用邀请：不能新建「私密/仅成员可见 + 非邀请」这种没人能进的小组。"""
    settings = get_settings()
    headers = _login(client, seeded, "student")
    # 切到生产口径：种子账号需临时放行才能继续用这个会话
    monkeypatch.setattr(settings, "app_env", "production")
    monkeypatch.setattr(settings, "allow_seed_accounts", True)

    blocked = client.post(
        "/api/forum/groups",
        headers=headers,
        json={"title": "私密组", "visibility": "private", "join_policy": "approve"},
    )
    assert blocked.status_code == 422, blocked.text

    members_blocked = client.post(
        "/api/forum/groups",
        headers=headers,
        json={"title": "仅成员组", "visibility": "members", "join_policy": "open"},
    )
    assert members_blocked.status_code == 422, members_blocked.text

    ok = client.post(
        "/api/forum/groups",
        headers=headers,
        json={"title": "校内组", "visibility": "campus", "join_policy": "approve"},
    )
    assert ok.status_code == 200, ok.text
