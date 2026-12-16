"""权限码体系的语义断言。

这套码此前是**装饰品**：

1. `permission_codes` 集合里装的是 `permission_id`，
   而校验时比的是 `code` —— 两边永远不匹配，接上也用不了。
2. 就算修好了存储，也**一个调用点都没有** ——
   管理员想给某个角色单独收掉「建小组」，得改代码而不是改配置。
3. 更深一层：项目里有**两套**权限码 ——
   `scripts/migrate_seed.py` 种一套，`tests/conftest.py` 种另一套。
   因为判定从没被调用，两套码一直相安无事；
   直到把判定真正接上，才发现测试跑的判定和开发库根本不是一回事。

这里把三件事都钉住。
"""

from __future__ import annotations

from app.core.permissions import (
    ALL_PERMISSION_CODES,
    PERMISSIONS,
    ROLE_PERMISSIONS,
    ROLES,
)
from app.models.users import Permission, Role, RolePermission, UserRole
from app.services.permission_service import load_user_context, require_permission


def _login(client, seeded, role="student") -> dict:
    r = client.post(
        "/api/auth/login",
        json={"account": role, "password": seeded["password"]},
    )
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


# ══════════════════════════════════════════════════════════════
# ① 存的是 code，不是 id
# ══════════════════════════════════════════════════════════════
def test_permission_codes_hold_codes_not_ids(client, db, seeded):
    """`permission_codes` 里必须是 code。

    早前装的是 `permission_id`（`perm_resource_read` 这种），
    而 `require_permission` 比的是 code（`resource:read`）——
    两边永远对不上。
    """
    ctx = load_user_context(db, seeded["accounts"]["student"])
    assert ctx.permission_codes, "学生至少应该有权限码"

    for code in ctx.permission_codes:
        assert code in ALL_PERMISSION_CODES, (
            f"权限码 {code!r} 不在体系里 —— 装进来的可能是 id 而不是 code"
        )
        assert not code.startswith("perm_"), "装进来的像是 permission_id 而不是 code"


def test_require_permission_accepts_granted_code(client, db, seeded):
    """有权限码时不该被拦。"""
    from app.core.errors import PermissionDenied

    ctx = load_user_context(db, seeded["accounts"]["teacher"])
    require_permission(ctx, "group:manage")  # 教师有 group:manage

    try:
        require_permission(ctx, "account:manage")
    except PermissionDenied:
        return  # 教师没有 account:manage，被拦是预期的
    raise AssertionError("教师不该有 account:manage")


def test_permission_denied_is_403(client, db, seeded):
    """缺权限码时接口返回 403。"""
    r = client.get(
        "/api/teacher/groups",
        headers=_login(client, seeded, "student"),
    )
    assert r.status_code == 403, f"学生不该进教师端，实际 {r.status_code}"


# ══════════════════════════════════════════════════════════════
# ② 权限码真的在守门
# ══════════════════════════════════════════════════════════════
def test_group_create_needs_permission(client, db, seeded):
    """建小组要 `group:create`。"""
    r = client.post(
        "/api/forum/groups",
        headers=_login(client, seeded, "student"),
        json={"title": "x", "join_policy": "open", "visibility": "campus"},
    )
    assert r.status_code == 200, r.text


def test_removing_permission_closes_the_door(client, db, seeded):
    """⚠️ 把权限码从角色上摘掉，操作立刻被拒。

    这是「权限码不是装饰品」的核心断言 ——
    早前判定硬写角色，管理员想收掉某项权限只能改代码。
    """
    # 摘掉学生的 group:create
    db.execute(
        RolePermission.__table__.delete().where(
            RolePermission.role_id == "role_student",
            RolePermission.permission_id == "perm_group_create",
        )
    )
    db.commit()

    r = client.post(
        "/api/forum/groups",
        headers=_login(client, seeded, "student"),
        json={"title": "x", "join_policy": "open", "visibility": "campus"},
    )
    assert r.status_code == 403, (
        f"摘掉 group:create 后建小组应被拒，实际 {r.status_code}"
    )


def test_resource_create_needs_permission(client, db, seeded):
    """创建资源要 `resource:write`（早前这里**完全没有权限判定**）。"""
    r = client.post(
        "/api/resources",
        headers=_login(client, seeded, "student"),
        json={
            "resource_type": "platform_note",
            "title": "测试笔记",
            "summary": "摘要",
            "body": "正文",
            "visibility": "campus",
            "license_code": "all_rights_reserved",
        },
    )
    assert r.status_code == 201, r.text

    # 摘掉权限后应被拒
    db.execute(
        RolePermission.__table__.delete().where(
            RolePermission.role_id == "role_student",
            RolePermission.permission_id == "perm_resource_write",
        )
    )
    db.commit()

    r2 = client.post(
        "/api/resources",
        headers=_login(client, seeded, "student"),
        json={
            "resource_type": "platform_note",
            "title": "再来一次",
            "summary": "摘要",
            "body": "正文",
            "visibility": "campus",
            "license_code": "all_rights_reserved",
        },
    )
    assert r2.status_code == 403, f"摘掉 resource:write 后应被拒，实际 {r2.status_code}"


def test_case_recommend_needs_permission(client, db, seeded):
    """发起推荐要 `case:recommend`（教师有，学生没有）。"""
    from app.models.resources import Resource
    from datetime import datetime

    if db.get(Resource, "case_probe") is None:
        db.add(
            Resource(
                id="case_probe",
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
        db.commit()

    # 教师有 case:recommend → 能发
    ok = client.post(
        "/api/case-authorizations",
        headers=_login(client, seeded, "teacher"),
        json={"case_id": "case_probe", "reason": "值得推荐"},
    )
    assert ok.status_code == 200, ok.text

    # 摘掉教师的 case:recommend → 发不了
    db.execute(
        RolePermission.__table__.delete().where(
            RolePermission.role_id == "role_teacher",
            RolePermission.permission_id == "perm_recommend",
        )
    )
    db.commit()

    blocked = client.post(
        "/api/case-authorizations",
        headers=_login(client, seeded, "teacher"),
        json={"case_id": "case_probe", "reason": "还想推荐"},
    )
    assert blocked.status_code == 403, (
        f"摘掉 case:recommend 后应被拒，实际 {blocked.status_code}"
    )


# ══════════════════════════════════════════════════════════════
# ③ 两套码不能再分叉
# ══════════════════════════════════════════════════════════════
def test_no_duplicate_permission_codes(client, db, seeded):
    """权限码不许重复（`permissions.code` 是唯一列，重复会插入失败）。"""
    codes = [p[1] for p in PERMISSIONS]
    assert len(codes) == len(set(codes)), "权限码有重复"


def test_role_grants_reference_real_permissions(client, db, seeded):
    """角色授权里的每个 permission id 都真实存在。"""
    known = {p[0] for p in PERMISSIONS}
    for role_id, perm_ids in ROLE_PERMISSIONS.items():
        assert role_id in {r[0] for r in ROLES}, f"角色 {role_id} 没定义"
        for pid in perm_ids:
            assert pid in known, f"角色 {role_id} 引用了不存在的权限 {pid}"


def test_seeded_permissions_match_the_single_source(client, db, seeded):
    """⭐ 测试库里的权限码必须与 app.core.permissions 完全一致。

    这一条是「两套码分叉」的防线 ——
    早前 conftest 自己种了另一套（moderation.review / user.manage…），
    与种子脚本那套分叉，却因为判定从没被调用而一直没人发现。
    """
    rows = db.query(Permission).all()
    actual = {p.code for p in rows}
    assert actual == set(ALL_PERMISSION_CODES), (
        "测试库里的权限码与 app.core.permissions 不一致："
        f"多出来 {actual - set(ALL_PERMISSION_CODES)}，"
        f"缺少 {set(ALL_PERMISSION_CODES) - actual}"
    )


def test_roles_are_assigned_to_accounts(client, db, seeded):
    """演示账号要有角色（否则权限码、角色判定全是空）。"""
    for role_code, user_id in seeded["accounts"].items():
        ur = db.query(UserRole).filter(UserRole.user_id == user_id).first()
        assert ur is not None, f"{role_code} 账号没有角色"
        role = db.get(Role, ur.role_id)
        assert role.code == role_code, f"{role_code} 账号的角色是 {role.code}"


def test_teacher_has_group_manage_but_student_does_not(client, db, seeded):
    """角色授权矩阵的一个具体断言（别改错了）。"""
    student_ctx = load_user_context(db, seeded["accounts"]["student"])
    teacher_ctx = load_user_context(db, seeded["accounts"]["teacher"])

    assert student_ctx.has_permission("group:create")
    assert not student_ctx.has_permission("group:manage")
    assert teacher_ctx.has_permission("group:manage")
    assert teacher_ctx.has_permission("case:recommend")
    assert not teacher_ctx.has_permission("account:manage")
    assert load_user_context(db, seeded["accounts"]["admin"]).has_permission(
        "account:manage"
    )
