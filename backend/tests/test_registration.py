"""注册与账号体系的语义断言。

覆盖 2026-12-03 的产品决策（D1/D2/D3）：

- **D1**：注册一律建学生账号，**不接受前端指定的角色**
- **D2**：教师/平台管理员由管理员在「账号与权限」里授予基础角色
- **D3**：「学校/院系」暂不入库

断言的是**结果本身**（能不能登录、拿到什么角色、错误是否可读），
不是「接口没报错」。
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from app.models.users import Role, User, UserRole


def _register(client, seeded, **overrides):
    payload = {
        "email": f"newuser_{uuid.uuid4().hex[:8]}@campus.test",
        "display_name": "新注册用户",
        "password": "campus2026",
        "agreement": True,
    }
    payload.update(overrides)
    return client.post("/api/auth/register", json=payload)


def _login(client, account, password="campus2026"):
    return client.post("/api/auth/login", json={"account": account, "password": password})


# ═════════════════════════════════════════════════════════════
# ① 注册成功
# ═════════════════════════════════════════════════════════════
def test_register_returns_usable_token(client, db, seeded):
    """注册成功后应直接拿到可用的 token，不必再登录一次。"""
    r = _register(client, seeded)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["access_token"], "没返回 token"
    assert body["user_id"]

    # 这个 token 必须真的能用
    me = client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {body['access_token']}"},
    )
    assert me.status_code == 200, f"注册拿到的 token 用不了：HTTP {me.status_code}"
    assert me.json()["user_id"] == body["user_id"]


def test_registered_account_is_student(client, db, seeded):
    """注册出来的账号只能是学生。"""
    r = _register(client, seeded)
    assert r.status_code == 201
    assert r.json()["role_codes"] == ["student"], (
        f"注册账号的角色不是 student：{r.json()['role_codes']}"
    )


def test_register_ignores_client_declared_role(client, db, seeded):
    """客户端即使声明了 teacher，也不该被采纳（D1）。"""
    r = client.post(
        "/api/auth/register",
        json={
            "email": f"sneaky_{uuid.uuid4().hex[:8]}@campus.test",
            "display_name": "想当教师的人",
            "password": "campus2026",
            "agreement": True,
            "role": "teacher",
            "role_code": "admin",
            "roles": ["admin"],
        },
    )
    assert r.status_code == 201, r.text
    assert r.json()["role_codes"] == ["student"], (
        f"客户端声明的角色被采纳了：{r.json()['role_codes']}"
    )


# ═════════════════════════════════════════════════════════════
# ② 校验与冲突：理由必须可读
# ═════════════════════════════════════════════════════════════
def test_duplicate_email_returns_409(client, db, seeded):
    """重复邮箱 → 409，不是 500。"""
    email = f"dup_{uuid.uuid4().hex[:8]}@campus.test"
    r1 = _register(client, seeded, email=email)
    assert r1.status_code == 201, r1.text
    r2 = _register(client, seeded, email=email)
    assert r2.status_code == 409, (
        f"重复邮箱应返回 409，实际 {r2.status_code}：{r2.text[:150]}"
    )


def test_weak_password_is_rejected_with_readable_reason(client, db, seeded):
    """弱密码 → 422，且理由要能直接显示给用户。"""
    r = _register(client, seeded, password="1234")
    assert r.status_code == 422, f"弱密码被接受：HTTP {r.status_code}"
    msg = r.text
    assert "密码" in msg, f"错误理由没提到密码：{msg[:150]}"


def test_password_without_digit_is_rejected(client, db, seeded):
    """纯字母密码也应被拒（登录页的强度规则要真正生效）。"""
    r = _register(client, seeded, password="abcdefghij")
    assert r.status_code == 422, f"纯字母密码被接受：HTTP {r.status_code}"


def test_invalid_email_is_rejected(client, db, seeded):
    """邮箱格式不对 → 422。"""
    r = _register(client, seeded, email="not-an-email")
    assert r.status_code == 422, f"非法邮箱被接受：HTTP {r.status_code}"


def test_register_requires_agreement(client, db, seeded):
    """未同意规则 → 拒绝。"""
    r = _register(client, seeded, agreement=False)
    assert r.status_code == 422, f"未同意协议仍可注册：HTTP {r.status_code}"


# ═════════════════════════════════════════════════════════════
# ③ 显示名称允许重名 —— 但登录不能因此崩
# ═════════════════════════════════════════════════════════════
def test_duplicate_display_name_is_allowed(client, db, seeded):
    """显示名称允许重名（它是给人看的，不当登录凭据）。"""
    name = f"同名用户_{uuid.uuid4().hex[:6]}"
    r1 = _register(client, seeded, display_name=name)
    r2 = _register(client, seeded, display_name=name)
    assert r1.status_code == 201, r1.text
    assert r2.status_code == 201, f"同名注册被拒：HTTP {r2.status_code} {r2.text[:150]}"


def test_login_by_display_name_with_duplicates_does_not_500(client, db, seeded):
    """重名账号用显示名登录 —— 早前 `scalar_one_or_none()` 会抛 500。"""
    name = f"歧义用户_{uuid.uuid4().hex[:6]}"
    _register(client, seeded, display_name=name, password="campus2026")
    _register(client, seeded, display_name=name, password="different2026")

    r = _login(client, name, "campus2026")
    assert r.status_code != 500, "重名登录直接 500 了"
    assert r.status_code in (200, 401, 409), (
        f"重名登录返回了预期外的状态：{r.status_code} {r.text[:120]}"
    )
    if r.status_code == 200:
        assert r.json()["display_name"] == name


def test_login_by_email_works_even_when_display_names_collide(client, db, seeded):
    """邮箱唯一 → 用邮箱登录永远能定位到唯一账号。"""
    name = f"撞名_{uuid.uuid4().hex[:6]}"
    email = f"unique_{uuid.uuid4().hex[:8]}@campus.test"
    _register(client, seeded, display_name=name, email=email)
    _register(client, seeded, display_name=name, email=f"other_{uuid.uuid4().hex[:6]}@campus.test")

    r = _login(client, email)
    assert r.status_code == 200, f"邮箱登录失败：HTTP {r.status_code} {r.text[:120]}"


# ═════════════════════════════════════════════════════════════
# ④ 基础角色授予（D2）—— 这是教师/管理员账号的唯一来源
# ═════════════════════════════════════════════════════════════
def test_admin_can_grant_teacher_role(client, db, seeded):
    """管理员给账号授予教师角色后，该账号登录应拿到 teacher。"""
    reg = _register(client, seeded)
    user_id = reg.json()["user_id"]

    admin_h = {"Authorization": f"Bearer {_login(client, 'admin', seeded['password']).json()['access_token']}"}
    r = client.post(
        f"/api/admin/accounts/{user_id}/action",
        headers=admin_h,
        json={"action": "assign", "role_code": "teacher", "reason": "测试授予教师角色"},
    )
    assert r.status_code == 200, f"授予基础角色失败：HTTP {r.status_code} {r.text[:200]}"

    # 该账号重新登录后应拿到 teacher
    users = db.execute(select(User).where(User.id == user_id)).scalars().all()
    assert users, "账号不见了"
    roles = [ur.role.code for ur in users[0].roles]
    assert "teacher" in roles, f"角色没写进去：{roles}"


def test_granting_base_role_requires_reason(client, db, seeded):
    """理由必填 —— 与既有高影响动作口径一致。"""
    reg = _register(client, seeded)
    user_id = reg.json()["user_id"]
    admin_h = {"Authorization": f"Bearer {_login(client, 'admin', seeded['password']).json()['access_token']}"}
    r = client.post(
        f"/api/admin/accounts/{user_id}/action",
        headers=admin_h,
        json={"action": "assign", "role_code": "teacher", "reason": ""},
    )
    assert r.status_code == 422, f"空理由被接受：HTTP {r.status_code}"


def test_cannot_revoke_last_student_role(client, db, seeded):
    """不能撤销最后一个 student —— 否则账号失去全部身份，谁也救不回来。"""
    reg = _register(client, seeded)
    user_id = reg.json()["user_id"]
    admin_h = {"Authorization": f"Bearer {_login(client, 'admin', seeded['password']).json()['access_token']}"}
    r = client.post(
        f"/api/admin/accounts/{user_id}/action",
        headers=admin_h,
        json={"action": "revoke", "role_code": "student", "reason": "测试"},
    )
    assert r.status_code == 422, f"撤销最后一个 student 被接受：HTTP {r.status_code}"
    roles = db.execute(
        select(UserRole).where(UserRole.user_id == user_id)
    ).scalars().all()
    assert roles, "学生角色被撤销了"
