"""V1.0 M16 余下三块：账号恢复、教师资格确认、隐私设置。

- 账号恢复：申请 → 管理员核验发一次性码 → 用码改密；不暴露账号是否存在；
  码一次性 + 30 分钟过期；**改密后旧 token 立即失效**。
- 教师资格确认：学生提交 → 管理员批准 → 授予 teacher 角色 + 通知。
- 隐私设置：三个开关都有真实生效点（提醒 / 成员列表 / 推荐）。
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta

from app.models.account_ops import (
    PasswordResetRequest,
    TeacherConfirmation,
    UserPrivacySetting,
)
from app.models.notification import Notification
from app.models.resources import ForumGroup, ForumGroupMember, Resource
from app.models.teacher_ops import ResourceCaseAuthorization


def _login(client, seeded, role: str = "student") -> dict:
    r = client.post(
        "/api/auth/login",
        json={"account": role, "password": seeded["password"]},
    )
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _request_reset(client, account: str = "student") -> None:
    r = client.post("/api/auth/password-reset/request", json={"account": account})
    assert r.status_code == 200, r.text


def _approve_reset(client, seeded, req_id: str) -> str:
    admin_h = _login(client, seeded, "admin")
    r = client.post(f"/api/admin/password-reset-requests/{req_id}/approve", headers=admin_h)
    assert r.status_code == 200, r.text
    return r.json()["code"]


# ══════════════════════════════════════════════════════════════
# ① 账号恢复
# ══════════════════════════════════════════════════════════════
def test_password_reset_request_does_not_reveal_account(client, db, seeded):
    """申请接口不暴露账号是否存在：查得到查不到都返回同一句话。"""
    r1 = client.post("/api/auth/password-reset/request", json={"account": "student"})
    r2 = client.post("/api/auth/password-reset/request", json={"account": "no-such-user"})
    assert r1.status_code == 200 and r2.status_code == 200
    assert r1.json()["message"] == r2.json()["message"], "两种情况的提示必须一样"

    rows = db.query(PasswordResetRequest).all()
    assert len(rows) == 1, f"只为存在的账号建一条申请，实际 {len(rows)}"
    assert rows[0].user_id == "u_student"


def test_password_reset_request_does_not_duplicate_pending(client, db, seeded):
    _request_reset(client)
    _request_reset(client)
    assert db.query(PasswordResetRequest).count() == 1, "同一账号重复申请不该刷屏"


def test_password_reset_full_flow(client, db, seeded):
    _request_reset(client, "student")
    req = db.query(PasswordResetRequest).first()
    assert req.status == "pending"

    # 非管理员不能审批
    r = client.post(
        f"/api/admin/password-reset-requests/{req.id}/approve",
        headers=_login(client, seeded, "student"),
    )
    assert r.status_code == 403, f"普通用户不能审批重置申请，实际 {r.status_code}"

    # 管理员看到待处理列表
    admin_h = _login(client, seeded, "admin")
    lst = client.get("/api/admin/password-reset-requests?status=pending", headers=admin_h)
    assert lst.status_code == 200
    assert lst.json()["total"] == 1
    assert lst.json()["items"][0]["user_id"] == "u_student"

    # 批准 → 一次性码（8 位数字）
    code = _approve_reset(client, seeded, req.id)
    assert len(code) == 8 and code.isdigit(), f"一次性码应为 8 位数字，实际 {code!r}"
    db.expire_all()
    req = db.get(PasswordResetRequest, req.id)
    assert req.status == "approved"
    assert req.code_hash and req.code_hash != code, "码不能明文存库"
    assert req.code_expires_at is not None

    # 错码被拒
    bad = client.post(
        "/api/auth/password-reset/confirm",
        json={"account": "student", "code": "00000000", "new_password": "newpass1234"},
    )
    assert bad.status_code == 400, f"错码应被拒，实际 {bad.status_code}"

    # 正确码改密
    ok = client.post(
        "/api/auth/password-reset/confirm",
        json={"account": "student", "code": code, "new_password": "newpass1234"},
    )
    assert ok.status_code == 200, ok.text

    # 旧密码失效、新密码可登录
    old = client.post("/api/auth/login", json={"account": "student", "password": seeded["password"]})
    assert old.status_code == 401, "旧密码应失效"
    new = client.post("/api/auth/login", json={"account": "student", "password": "newpass1234"})
    assert new.status_code == 200, "新密码应能登录"

    # 码只能用一次
    again = client.post(
        "/api/auth/password-reset/confirm",
        json={"account": "student", "code": code, "new_password": "another1234"},
    )
    assert again.status_code == 400, "同一个码不能再用第二次"

    db.expire_all()
    assert db.get(PasswordResetRequest, req.id).status == "used"


def test_password_reset_code_expires(client, db, seeded):
    _request_reset(client, "student")
    req = db.query(PasswordResetRequest).first()
    code = _approve_reset(client, seeded, req.id)

    # 把过期时间拨到过去
    req = db.get(PasswordResetRequest, req.id)
    req.code_expires_at = datetime.now() - timedelta(minutes=1)
    db.commit()

    r = client.post(
        "/api/auth/password-reset/confirm",
        json={"account": "student", "code": code, "new_password": "newpass1234"},
    )
    assert r.status_code == 400, f"过期的码应被拒，实际 {r.status_code}"


def test_password_reset_weak_password_rejected(client, db, seeded):
    _request_reset(client, "student")
    req = db.query(PasswordResetRequest).first()
    code = _approve_reset(client, seeded, req.id)

    r = client.post(
        "/api/auth/password-reset/confirm",
        json={"account": "student", "code": code, "new_password": "123"},
    )
    assert r.status_code == 422, f"弱密码应 422，实际 {r.status_code}"


def test_old_token_invalid_after_password_reset(client, db, seeded):
    """改密后旧 token 立即失效 —— 别人拿着旧 token 进不来。"""
    old_h = _login(client, seeded, "student")
    assert client.get("/api/auth/me", headers=old_h).status_code == 200

    _request_reset(client, "student")
    req = db.query(PasswordResetRequest).first()
    code = _approve_reset(client, seeded, req.id)
    ok = client.post(
        "/api/auth/password-reset/confirm",
        json={"account": "student", "code": code, "new_password": "newpass1234"},
    )
    assert ok.status_code == 200, ok.text

    r = client.get("/api/auth/me", headers=old_h)
    assert r.status_code == 401, f"改密后旧 token 应失效，实际 {r.status_code}"


def test_password_reset_reject_flow(client, db, seeded):
    _request_reset(client, "student")
    req = db.query(PasswordResetRequest).first()
    admin_h = _login(client, seeded, "admin")
    r = client.post(
        f"/api/admin/password-reset-requests/{req.id}/reject",
        headers=admin_h,
        json={"reason": "核验未通过"},
    )
    assert r.status_code == 200, r.text
    db.expire_all()
    assert db.get(PasswordResetRequest, req.id).status == "rejected"


# ══════════════════════════════════════════════════════════════
# ② 教师资格确认
# ══════════════════════════════════════════════════════════════
def test_teacher_confirmation_submit_and_approve(client, db, seeded):
    h = _login(client, seeded, "student")
    r = client.post(
        "/api/account/teacher-confirmation",
        headers=h,
        json={"teacher_no": "T2026001", "department": "计算机学院", "note": "任课教师"},
    )
    assert r.status_code == 201, r.text
    cid = r.json()["id"]

    # 重复提交 → 409
    r2 = client.post(
        "/api/account/teacher-confirmation",
        headers=h,
        json={"teacher_no": "T2026001", "department": "计算机学院"},
    )
    assert r2.status_code == 409

    # 我的申请
    mine = client.get("/api/account/teacher-confirmation/mine", headers=h).json()
    assert mine["item"]["status"] == "pending"
    assert mine["is_teacher"] is False

    # 管理员看到待处理
    admin_h = _login(client, seeded, "admin")
    lst = client.get("/api/admin/teacher-confirmations?status=pending", headers=admin_h)
    assert lst.json()["total"] == 1

    # 非管理员不能批准
    r3 = client.post(
        f"/api/admin/teacher-confirmations/{cid}/approve",
        headers=_login(client, seeded, "teacher"),
    )
    assert r3.status_code == 403

    # 批准 → 授予 teacher 角色
    ap = client.post(f"/api/admin/teacher-confirmations/{cid}/approve", headers=admin_h)
    assert ap.status_code == 200, ap.text

    relog = client.post(
        "/api/auth/login", json={"account": "student", "password": seeded["password"]}
    )
    assert "teacher" in relog.json()["role_codes"], "批准后应获得 teacher 角色"

    # 通知送达本人
    notes = db.query(Notification).filter(Notification.user_id == "u_student").all()
    assert any(n.kind == "teacher_confirmation" for n in notes), "批准后应发通知"

    # 重复批准 → 409
    again = client.post(f"/api/admin/teacher-confirmations/{cid}/approve", headers=admin_h)
    assert again.status_code == 409


def test_teacher_confirmation_reject(client, db, seeded):
    h = _login(client, seeded, "student")
    cid = client.post(
        "/api/account/teacher-confirmation",
        headers=h,
        json={"teacher_no": "T2026002", "department": "数学学院"},
    ).json()["id"]

    admin_h = _login(client, seeded, "admin")
    r = client.post(
        f"/api/admin/teacher-confirmations/{cid}/reject",
        headers=admin_h,
        json={"reason": "工号核验未通过"},
    )
    assert r.status_code == 200, r.text

    # 没有授予 teacher 角色
    relog = client.post(
        "/api/auth/login", json={"account": "student", "password": seeded["password"]}
    )
    assert "teacher" not in relog.json()["role_codes"]

    notes = db.query(Notification).filter(Notification.user_id == "u_student").all()
    assert any(n.kind == "teacher_confirmation" and "未通过" in n.title for n in notes)


def test_teacher_cannot_submit_teacher_confirmation(client, db, seeded):
    """已是教师 → 409（无需再次确认）。"""
    r = client.post(
        "/api/account/teacher-confirmation",
        headers=_login(client, seeded, "teacher"),
        json={"teacher_no": "T1", "department": "计算机学院"},
    )
    assert r.status_code == 409


# ══════════════════════════════════════════════════════════════
# ③ 隐私设置
# ══════════════════════════════════════════════════════════════
def test_privacy_defaults_all_true(client, db, seeded):
    r = client.get("/api/account/privacy", headers=_login(client, seeded, "student"))
    assert r.status_code == 200
    assert r.json() == {
        "allow_teacher_remind": True,
        "show_in_member_list": True,
        "allow_case_recommend": True,
    }


def test_privacy_put_and_get(client, db, seeded):
    h = _login(client, seeded, "student")
    r = client.put(
        "/api/account/privacy",
        headers=h,
        json={
            "allow_teacher_remind": False,
            "show_in_member_list": False,
            "allow_case_recommend": False,
        },
    )
    assert r.status_code == 200, r.text
    assert r.json()["allow_teacher_remind"] is False

    g = client.get("/api/account/privacy", headers=h).json()
    assert g == {
        "allow_teacher_remind": False,
        "show_in_member_list": False,
        "allow_case_recommend": False,
    }
    assert db.get(UserPrivacySetting, "u_student") is not None


def _seed_case_auth(db) -> None:
    db.add(
        Resource(
            id="res_privacy_case",
            resource_type="project_case",
            title="隐私测试案例",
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
            id="CA-PRIV",
            requested_by="u_teacher",
            case_id="res_privacy_case",
            case_title="隐私测试案例",
            student_id="u_student",
            sections=json.dumps({"summary": "ask"}, ensure_ascii=False),
            state="pending",
            updated_at=datetime.now(),
        )
    )
    db.commit()


def test_privacy_teacher_remind_blocked_when_disabled(client, db, seeded):
    _seed_case_auth(db)
    h_student = _login(client, seeded, "student")
    client.put(
        "/api/account/privacy",
        headers=h_student,
        json={"allow_teacher_remind": False, "show_in_member_list": True, "allow_case_recommend": True},
    )

    r = client.post(
        "/api/teacher/authorizations/CA-PRIV/remind",
        headers=_login(client, seeded, "teacher"),
        json={"note": "请确认"},
    )
    assert r.status_code == 409, f"学生关闭提醒后应被拒，实际 {r.status_code}"

    # 打开后可以提醒
    client.put(
        "/api/account/privacy",
        headers=h_student,
        json={"allow_teacher_remind": True, "show_in_member_list": True, "allow_case_recommend": True},
    )
    r2 = client.post(
        "/api/teacher/authorizations/CA-PRIV/remind",
        headers=_login(client, seeded, "teacher"),
        json={"note": "请确认"},
    )
    assert r2.status_code == 200, r2.text


def _seed_group_with_members(db) -> None:
    now = datetime.now()
    db.add(
        ForumGroup(
            id="TG-PRIV",
            name="隐私测试小组",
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
            id="TG-PRIV:u_teacher", group_id="TG-PRIV", user_id="u_teacher", role="owner", joined_at=now
        )
    )
    db.add(
        ForumGroupMember(
            id="TG-PRIV:u_student", group_id="TG-PRIV", user_id="u_student", role="member", joined_at=now
        )
    )
    db.commit()


def test_privacy_member_list_hides_display_name(client, db, seeded):
    _seed_group_with_members(db)
    h_student = _login(client, seeded, "student")
    client.put(
        "/api/account/privacy",
        headers=h_student,
        json={"allow_teacher_remind": True, "show_in_member_list": False, "allow_case_recommend": True},
    )

    r = client.get(
        "/api/forum/groups/TG-PRIV/members",
        headers=_login(client, seeded, "teacher"),
    )
    assert r.status_code == 200, r.text
    items = {x["user_id"]: x for x in r.json()["items"]}
    assert items["u_student"]["display_name"] == "匿名成员", (
        f"关闭显示后应为匿名成员，实际 {items['u_student']['display_name']}"
    )
    assert items["u_teacher"]["display_name"] == "teacher", "其他成员不受影响"


def test_privacy_case_recommend_blocked_when_disabled(client, db, seeded):
    db.add(
        Resource(
            id="res_privacy_case2",
            resource_type="project_case",
            title="隐私测试案例二",
            status="published",
            visibility="campus",
            license_code="all_rights_reserved",
            author_id="u_student",
            created_by="u_student",
            created_at=datetime.now(),
        )
    )
    db.commit()

    h_student = _login(client, seeded, "student")
    client.put(
        "/api/account/privacy",
        headers=h_student,
        json={"allow_teacher_remind": True, "show_in_member_list": True, "allow_case_recommend": False},
    )

    r = client.post(
        "/api/case-authorizations",
        headers=_login(client, seeded, "teacher"),
        json={"case_id": "res_privacy_case2", "reason": "推荐"},
    )
    assert r.status_code == 409, f"作者关闭推荐后应被拒，实际 {r.status_code}"
