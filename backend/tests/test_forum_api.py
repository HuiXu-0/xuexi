"""论坛读接口的语义断言。

论坛列表页早前只读前端静态数据 —— 后端有 `forum_groups` / `forum_posts`
两张表、种子也导入了内容，却**没有任何读接口**，所以论坛页既读不到后端
写入的内容，也没法把新建的帖子落库。

这里断言的是「接口真的返回了库里那些内容，且可见范围过滤生效」。

注意：测试库是空的（conftest 只种角色/权限/账号，不种内容），
所以本文件自己造小组与帖子。
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime

from app.models.resources import ForumGroup, ForumPost


def _login(client, seeded, role="student"):
    r = client.post(
        "/api/auth/login",
        json={"account": role, "password": seeded["password"]},
    )
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _make_group(db, *, name=None, visibility="campus", status="active") -> str:
    gid = f"fg_{uuid.uuid4().hex[:10]}"
    db.add(
        ForumGroup(
            id=gid,
            name=name or f"测试小组 {gid[-4:]}",
            description="用于验证论坛接口的测试小组",
            creator_id="u_student",
            join_policy="approve",
            visibility=visibility,
            status=status,
            channels=json.dumps(
                [{"key": "general", "label": "综合讨论", "enabled": True, "count": 2}],
                ensure_ascii=False,
            ),
            rules=json.dumps([{"key": "r1", "label": "友善交流", "enabled": True}], ensure_ascii=False),
            member_count=7,
            created_at=datetime.now(),
        )
    )
    db.commit()
    return gid


def _make_post(db, *, group_id=None, title=None, status="published") -> str:
    pid = f"fp_{uuid.uuid4().hex[:10]}"
    db.add(
        ForumPost(
            id=pid,
            group_id=group_id,
            parent_post_id=None,
            author_id="u_student",
            title=title or f"测试帖子 {pid[-4:]}",
            body="这是用于验证论坛读接口的正文内容。",
            kind="discussion",
            status=status,
            created_at=datetime.now(),
        )
    )
    db.commit()
    return pid


# ═════════════════════════════════════════════════════════════
# ① 小组
# ═════════════════════════════════════════════════════════════
def test_forum_groups_endpoint_returns_groups(client, db, seeded):
    """小组列表接口要真的返回库里的组。"""
    gid = _make_group(db, name="嵌入式实践学习小组")
    r = client.get("/api/forum/groups", headers=_login(client, seeded))
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    assert items, "论坛小组接口返回空"
    assert gid in {g["group_id"] for g in items}, "刚建的组没出现在接口结果里"


def test_forum_group_payload_has_parsed_channels(client, db, seeded):
    """channels / rules 在库里是 JSON 文本，接口要返回数组。

    前端要按频道渲染，返回字符串就没法用。
    """
    _make_group(db)
    r = client.get("/api/forum/groups", headers=_login(client, seeded))
    items = r.json()["items"]
    assert items
    for g in items:
        assert isinstance(g["channels"], list), f"channels 不是数组：{type(g['channels'])}"
        assert isinstance(g["rules"], list), f"rules 不是数组：{type(g['rules'])}"
    first = items[0]
    assert first["channels"], "解析出来的频道是空的"
    assert first["channels"][0]["label"], "频道没有标签"


def test_forum_group_payload_has_member_count(client, db, seeded):
    """成员数量要带上 —— 小组卡片要显示。"""
    _make_group(db)
    r = client.get("/api/forum/groups", headers=_login(client, seeded))
    assert r.json()["items"][0]["member_count"] == 7


# ═════════════════════════════════════════════════════════════
# ② 帖子
# ═════════════════════════════════════════════════════════════
def test_forum_posts_endpoint_returns_posts(client, db, seeded):
    """帖子列表接口要真的返回库里的帖子。"""
    pid = _make_post(db, title="从点亮 LED 开始")
    r = client.get("/api/forum/posts", headers=_login(client, seeded))
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    assert items, "论坛帖子接口返回空"
    assert pid in {p["post_id"] for p in items}


def test_forum_posts_have_body_and_title(client, db, seeded):
    """帖子要有标题与正文 —— 前端列表直接显示它们。"""
    _make_post(db)
    r = client.get("/api/forum/posts", headers=_login(client, seeded))
    for p in r.json()["items"]:
        assert p["title"], "帖子没有标题"
        assert p["body"] is not None, "帖子没有正文"


def test_forum_posts_exclude_unpublished(client, db, seeded):
    """未发布的帖子不该出现在列表里。"""
    pid = _make_post(db, title="待审帖子", status="draft")
    r = client.get("/api/forum/posts", headers=_login(client, seeded))
    assert pid not in {p["post_id"] for p in r.json()["items"]}


def test_forum_posts_can_filter_by_group(client, db, seeded):
    """按小组过滤要生效。"""
    gid = _make_group(db)
    in_group = _make_post(db, group_id=gid, title="组内帖子")
    other = _make_post(db, group_id=None, title="组外帖子")

    r = client.get(f"/api/forum/posts?group_id={gid}", headers=_login(client, seeded))
    ids = {p["post_id"] for p in r.json()["items"]}
    assert in_group in ids
    assert other not in ids


# ═════════════════════════════════════════════════════════════
# ③ 可见范围
# ═════════════════════════════════════════════════════════════
def test_guest_only_sees_public_groups(client, db, seeded):
    """未登录访客只能看到公开小组。"""
    _make_group(db, name="公开组", visibility="public")
    _make_group(db, name="校内组", visibility="campus")
    r = client.get("/api/forum/groups")
    assert r.status_code == 200, r.text
    for g in r.json()["items"]:
        assert g["visibility"] == "public", f"访客看到了 {g['visibility']} 范围的小组"
