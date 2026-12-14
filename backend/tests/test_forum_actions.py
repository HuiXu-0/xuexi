"""论坛写接口的语义断言。

论坛此前只有读接口（`GET /api/forum/groups`、`GET /api/forum/posts`）——
小组、帖子、加入全都只能写浏览器内存，刷新就没了，别的用户也看不到。

这里断言三件事：
  1. 写操作真的落库（不是又一份本地演示态）
  2. 权限边界守得住（非成员发不了帖、非管理者改不了组、owner 不能退组）
  3. 高影响动作留下审计痕迹
"""

from __future__ import annotations

import json
from datetime import datetime

from sqlalchemy import func, select

from app.models.audit import AuditEvent
from app.models.resources import ForumGroup, ForumGroupMember, ForumPost
from app.models.teacher_ops import ForumJoinRequest
from app.models.users import ScopeGrant, UserCapability


def _login(client, seeded, role="student") -> dict:
    r = client.post(
        "/api/auth/login",
        json={"account": role, "password": seeded["password"]},
    )
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _make_group(client, seeded, role="student", **overrides) -> str:
    """建一个小组，返回 group_id。"""
    payload = {
        "title": "测试小组",
        "description": "小组简介",
        "join_policy": "open",
        "visibility": "campus",
    }
    payload.update(overrides)
    r = client.post("/api/forum/groups", headers=_login(client, seeded, role), json=payload)
    assert r.status_code == 200, r.text
    return r.json()["group_id"]


# ══════════════════════════════════════════════════════════════
# ① 建小组
# ══════════════════════════════════════════════════════════════
def test_create_group_persists_and_makes_creator_owner(client, db, seeded):
    """建小组：落库、创建者是 owner、拿到 group_owner 能力位。"""
    r = client.post(
        "/api/forum/groups",
        headers=_login(client, seeded, "student"),
        json={
            "title": "算法共学小组",
            "description": "一起刷题",
            "join_policy": "open",
            "visibility": "campus",
            "tags": ["算法"],
        },
    )
    assert r.status_code == 200, r.text
    gid = r.json()["group_id"]

    group = db.get(ForumGroup, gid)
    assert group is not None, "小组没落库"
    assert group.name == "算法共学小组"
    assert group.creator_id == "u_student"
    assert group.member_count == 1
    assert json.loads(group.tags) == ["算法"]

    member = db.get(ForumGroupMember, f"{gid}:u_student")
    assert member is not None, "创建者没进成员表"
    assert member.role == "owner"

    # 能力位：没有它，创建者管不了自己建的组
    cap = db.execute(
        UserCapability.__table__.select().where(
            UserCapability.user_id == "u_student",
            UserCapability.code == "group_owner",
        )
    ).first()
    assert cap is not None, "创建者没拿到 group_owner 能力位"
    sg = db.get(ScopeGrant, cap.scope_grant_id)
    assert sg is not None
    assert gid in sg.group_ids, "能力位的范围里没有这个小组"


def test_create_group_rejects_bad_vocab(client, db, seeded):
    """加入方式 / 可见范围必须是受控词表。"""
    headers = _login(client, seeded, "student")
    r1 = client.post(
        "/api/forum/groups",
        headers=headers,
        json={"title": "x", "join_policy": "apply"},  # 前端旧写法 apply
    )
    assert r1.status_code == 400, f"非法 join_policy 应被拒，实际 {r1.status_code}"

    r2 = client.post(
        "/api/forum/groups",
        headers=headers,
        json={"title": "x", "visibility": "personal"},  # 笔记那套词
    )
    assert r2.status_code == 400, f"非法 visibility 应被拒，实际 {r2.status_code}"


def test_create_group_requires_login(client, db, seeded):
    """未登录不能建小组。"""
    r = client.post("/api/forum/groups", json={"title": "x"})
    assert r.status_code == 401, f"未登录应被拒，实际 {r.status_code}"


def test_create_group_writes_audit(client, db, seeded):
    """建小组是留痕动作。"""
    before = db.query(AuditEvent).count()
    _make_group(client, seeded, "student")
    assert db.query(AuditEvent).count() == before + 1
    event = (
        db.query(AuditEvent).filter(AuditEvent.action == "forum.group_create").first()
    )
    assert event is not None, "建小组没写审计"


# ══════════════════════════════════════════════════════════════
# ② 加入小组
# ══════════════════════════════════════════════════════════════
def test_join_open_group_adds_member(client, db, seeded):
    """开放加入：直接进，成员数 +1。"""
    gid = _make_group(client, seeded, "teacher", join_policy="open")
    r = client.post(
        f"/api/forum/groups/{gid}/members",
        headers=_login(client, seeded, "student"),
        json={},
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "joined"

    assert db.get(ForumGroupMember, f"{gid}:u_student") is not None
    group = db.get(ForumGroup, gid)
    assert group.member_count == 2, f"成员数应为 2，实际 {group.member_count}"


def test_join_approve_group_creates_request(client, db, seeded):
    """需审批：产生一条待处理申请，成员数不变。"""
    gid = _make_group(client, seeded, "teacher", join_policy="approve")
    r = client.post(
        f"/api/forum/groups/{gid}/members",
        headers=_login(client, seeded, "student"),
        json={"reason": "想跟着做项目"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "pending"

    req = db.execute(
        ForumJoinRequest.__table__.select().where(
            ForumJoinRequest.group_id == gid,
            ForumJoinRequest.status == "pending",
        )
    ).first()
    assert req is not None, "没有产生加入申请"

    assert db.get(ForumGroupMember, f"{gid}:u_student") is None, "还没批就不该是成员"
    assert db.get(ForumGroup, gid).member_count == 1


def test_join_invite_group_requires_code(client, db, seeded):
    """仅邀请：邀请码不对要拒。"""
    gid = _make_group(client, seeded, "teacher", join_policy="invite")
    r = client.post(
        f"/api/forum/groups/{gid}/members",
        headers=_login(client, seeded, "student"),
        json={"invite_code": "wrong"},
    )
    assert r.status_code == 403, f"错误邀请码应被拒，实际 {r.status_code}"

    group = db.get(ForumGroup, gid)
    assert group.invite_code, "invite 模式应该生成邀请码"

    r2 = client.post(
        f"/api/forum/groups/{gid}/members",
        headers=_login(client, seeded, "student"),
        json={"invite_code": group.invite_code},
    )
    assert r2.status_code == 200, r2.text
    assert r2.json()["status"] == "joined"


def test_join_course_group_tells_user_to_ask_teacher(client, db, seeded):
    """按课程开放：暂不支持自助加入，要说清楚。"""
    gid = _make_group(client, seeded, "teacher", join_policy="course")
    r = client.post(
        f"/api/forum/groups/{gid}/members",
        headers=_login(client, seeded, "student"),
        json={},
    )
    assert r.status_code == 409, f"应提示联系教师，实际 {r.status_code}"
    assert "教师" in r.json()["detail"]


def test_cannot_join_twice(client, db, seeded):
    """重复加入要挡住。"""
    gid = _make_group(client, seeded, "teacher", join_policy="open")
    headers = _login(client, seeded, "student")
    assert client.post(f"/api/forum/groups/{gid}/members", headers=headers, json={}).status_code == 200
    r = client.post(f"/api/forum/groups/{gid}/members", headers=headers, json={})
    assert r.status_code == 409, f"重复加入应被拒，实际 {r.status_code}"


def test_leave_group_removes_member(client, db, seeded):
    """退出小组：成员数 -1。"""
    gid = _make_group(client, seeded, "teacher", join_policy="open")
    headers = _login(client, seeded, "student")
    client.post(f"/api/forum/groups/{gid}/members", headers=headers, json={})

    r = client.delete(f"/api/forum/groups/{gid}/members/me", headers=headers)
    assert r.status_code == 200, r.text
    assert db.get(ForumGroupMember, f"{gid}:u_student") is None
    assert db.get(ForumGroup, gid).member_count == 1


def test_owner_cannot_leave_own_group(client, db, seeded):
    """创建者不能直接退出 —— 得先移交或归档。"""
    gid = _make_group(client, seeded, "student", join_policy="open")
    r = client.delete(
        f"/api/forum/groups/{gid}/members/me",
        headers=_login(client, seeded, "student"),
    )
    assert r.status_code == 409, f"owner 退组应被拒，实际 {r.status_code}"


def test_members_list(client, db, seeded):
    """成员列表。"""
    gid = _make_group(client, seeded, "teacher", join_policy="open")
    client.post(
        f"/api/forum/groups/{gid}/members",
        headers=_login(client, seeded, "student"),
        json={},
    )
    r = client.get(
        f"/api/forum/groups/{gid}/members",
        headers=_login(client, seeded, "student"),
    )
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    assert len(items) == 2
    roles = {m["user_id"]: m["role"] for m in items}
    assert roles["u_teacher"] == "owner"
    assert roles["u_student"] == "member"


# ══════════════════════════════════════════════════════════════
# ③ 改小组
# ══════════════════════════════════════════════════════════════
def test_creator_can_update_group(client, db, seeded):
    """创建者能改自己建的组。"""
    gid = _make_group(client, seeded, "teacher")
    r = client.patch(
        f"/api/forum/groups/{gid}",
        headers=_login(client, seeded, "teacher"),
        json={"title": "改过的名字", "status": "archived"},
    )
    assert r.status_code == 200, r.text
    group = db.get(ForumGroup, gid)
    assert group.name == "改过的名字"
    assert group.status == "archived"


def test_non_manager_cannot_update_group(client, db, seeded):
    """非管理者改不了组（§6.2：教师不得越权访问他人的小组）。"""
    gid = _make_group(client, seeded, "teacher")
    r = client.patch(
        f"/api/forum/groups/{gid}",
        headers=_login(client, seeded, "student"),
        json={"title": "我要改名"},
    )
    assert r.status_code == 403, f"越权改组应被拒，实际 {r.status_code}"
    assert db.get(ForumGroup, gid).name == "测试小组"


# ══════════════════════════════════════════════════════════════
# ④ 发帖 / 回帖
# ══════════════════════════════════════════════════════════════
def test_create_post_persists(client, db, seeded):
    """发帖落库。"""
    gid = _make_group(client, seeded, "student", join_policy="open")
    r = client.post(
        "/api/forum/posts",
        headers=_login(client, seeded, "student"),
        json={
            "title": "串口丢帧怎么查",
            "body": "115200 时偶发丢包",
            "group_id": gid,
            "kind": "question",
        },
    )
    assert r.status_code == 200, r.text
    pid = r.json()["post_id"]
    post = db.get(ForumPost, pid)
    assert post is not None, "帖子没落库"
    assert post.group_id == gid
    assert post.author_id == "u_student"
    assert post.kind == "question"


def test_non_member_cannot_post_in_members_group(client, db, seeded):
    """`members` 可见范围的小组只允许成员发帖。"""
    gid = _make_group(client, seeded, "teacher", join_policy="approve", visibility="members")
    r = client.post(
        "/api/forum/posts",
        headers=_login(client, seeded, "student"),
        json={"title": "越权帖", "body": "x", "group_id": gid},
    )
    assert r.status_code == 403, f"非成员发帖应被拒，实际 {r.status_code}"


def test_member_can_post_in_members_group(client, db, seeded):
    """成员当然能发。"""
    gid = _make_group(client, seeded, "teacher", join_policy="open", visibility="members")
    client.post(
        f"/api/forum/groups/{gid}/members",
        headers=_login(client, seeded, "student"),
        json={},
    )
    r = client.post(
        "/api/forum/posts",
        headers=_login(client, seeded, "student"),
        json={"title": "组内帖", "body": "x", "group_id": gid},
    )
    assert r.status_code == 200, r.text


def test_cannot_post_to_archived_group(client, db, seeded):
    """归档的小组不能发帖。"""
    gid = _make_group(client, seeded, "student")
    client.patch(
        f"/api/forum/groups/{gid}",
        headers=_login(client, seeded, "student"),
        json={"status": "archived"},
    )
    r = client.post(
        "/api/forum/posts",
        headers=_login(client, seeded, "student"),
        json={"title": "归档组里的帖", "body": "x", "group_id": gid},
    )
    assert r.status_code == 409, f"归档小组发帖应被拒，实际 {r.status_code}"


def test_reply_post_links_parent(client, db, seeded):
    """回帖要挂到父帖上。"""
    gid = _make_group(client, seeded, "student", join_policy="open")
    parent = client.post(
        "/api/forum/posts",
        headers=_login(client, seeded, "student"),
        json={"title": "原帖", "body": "x", "group_id": gid},
    ).json()["post_id"]

    r = client.post(
        f"/api/forum/posts/{parent}/replies",
        headers=_login(client, seeded, "student"),
        json={"body": "试试降低波特率"},
    )
    assert r.status_code == 200, r.text
    reply = db.get(ForumPost, r.json()["post_id"])
    assert reply.parent_post_id == parent
    assert reply.group_id == gid


def test_reply_to_missing_post(client, db, seeded):
    """回一个不存在的帖子。"""
    r = client.post(
        "/api/forum/posts/fp_not_exist/replies",
        headers=_login(client, seeded, "student"),
        json={"body": "x"},
    )
    assert r.status_code == 404, f"应 404，实际 {r.status_code}"


def test_post_requires_login(client, db, seeded):
    """未登录不能发帖。"""
    r = client.post("/api/forum/posts", json={"title": "x", "body": "y"})
    assert r.status_code == 401, f"未登录应被拒，实际 {r.status_code}"


def test_post_kind_vocab(client, db, seeded):
    """内容类型是受控词表。"""
    r = client.post(
        "/api/forum/posts",
        headers=_login(client, seeded, "student"),
        json={"title": "x", "body": "y", "kind": "whatever"},
    )
    assert r.status_code == 400, f"非法 kind 应被拒，实际 {r.status_code}"


# ══════════════════════════════════════════════════════════════
# ⑤ 已有数据不能被破坏
# ══════════════════════════════════════════════════════════════
def test_member_count_matches_real_members(client, db, seeded):
    """member_count 与真实成员数必须一致。

    一个说「成员 18 人」、另一个列出来只有 2 个人，用户一比对就发现是假的。

    注：测试库是空的（conftest 只建表不种数据），
    所以这里自己建组、自己加人，再对账。
    """
    gid = _make_group(client, seeded, "teacher", join_policy="open")
    client.post(
        f"/api/forum/groups/{gid}/members",
        headers=_login(client, seeded, "student"),
        json={},
    )

    r = client.get("/api/forum/groups", headers=_login(client, seeded, "student"))
    assert r.status_code == 200, r.text
    g = next(x for x in r.json()["items"] if x["group_id"] == gid)

    real = db.execute(
        select(func.count())
        .select_from(ForumGroupMember)
        .where(ForumGroupMember.group_id == gid)
    ).scalar_one()
    assert g["member_count"] == real == 2, (
        f"member_count={g['member_count']} 与真实成员数 {real} 对不上"
    )
