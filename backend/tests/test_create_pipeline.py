"""创建闭环的语义断言：内容建出来后，扩展表里必须真的有行。

早前 `create_resource` 只按「payload 里有 body / 有 url」决定建哪张扩展表，
完全不看 resource_type。后果：

- `resource_competitions` / `resource_project_cases` /
  `resource_official_notices` **三张表从来没有过任何一行**
- 竞赛的「主办方」「日期确定性」、案例的「授权状态」
  在数据库层面根本不存在，卡片上永远不显示
- 竞赛的 url 被塞进外链表、案例的 body 被塞进笔记表 —— 串表了
- `license_code` 是受控词表列，但接口接受自由文本；
  列是 `varchar(32)` 且 MySQL 开着严格模式 ——
  **超 32 字符直接 500**，用户以为提交成功、其实库里什么都没有
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from app.models.resources import (
    Resource,
    ResourceCompetition,
    ResourceExternal,
    ResourceNote,
    ResourceOfficialNotice,
    ResourceProjectCase,
)


def _login(client, seeded, role="student"):
    r = client.post(
        "/api/auth/login",
        json={"account": role, "password": seeded["password"]},
    )
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _create(client, seeded, *, role="student", **overrides):
    payload = {
        "resource_type": "platform_note",
        "title": "测试内容",
        "summary": "摘要",
        "body": "正文",
        "visibility": "campus",
        "license_code": "all_rights_reserved",
        "tags": ["测试标签"],
    }
    payload.update(overrides)
    return client.post("/api/resources", headers=_login(client, seeded, role), json=payload)


# ═════════════════════════════════════════════════════════════
# ① 每种类型都必须在自己的扩展表里留下行
# ═════════════════════════════════════════════════════════════
def test_competition_creates_competition_row(client, db, seeded):
    """竞赛 → resource_competitions，且主办方与日期确定性真的存进去了。"""
    r = _create(
        client,
        seeded,
        resource_type="competition",
        title="程序设计能力挑战",
        organizer="陕西科技大学信息学院",
        url="https://contest.example.edu",
        date_certainty="official_confirmed",
    )
    assert r.status_code == 201, r.text
    rid = r.json()["resource_id"]

    row = db.execute(
        select(ResourceCompetition).where(ResourceCompetition.resource_id == rid)
    ).scalar_one_or_none()
    assert row is not None, "resource_competitions 里没有这一行 —— 竞赛字段无处可存"
    assert row.organizer == "陕西科技大学信息学院"
    assert row.date_certainty == "official_confirmed"

    card = client.get(f"/api/resources/{rid}", headers=_login(client, seeded))
    assert card.json()["organizer"] == "陕西科技大学信息学院", "卡片上看不到主办方"
    assert card.json()["date_certainty"] == "official_confirmed", "卡片上看不到日期确定性"


def test_project_case_creates_case_row(client, db, seeded):
    """案例 → resource_project_cases，授权状态存得进去。"""
    r = _create(
        client,
        seeded,
        resource_type="project_case",
        title="从想法到原型",
        body="内容公开说明",
        project_goal="做出一个能跑起来的原型",
        authorization_state="confirmed",
        team_members="张三、李四",
    )
    assert r.status_code == 201, r.text
    rid = r.json()["resource_id"]

    row = db.execute(
        select(ResourceProjectCase).where(ResourceProjectCase.resource_id == rid)
    ).scalar_one_or_none()
    assert row is not None, "resource_project_cases 里没有这一行"
    assert row.authorization_state == "confirmed"
    assert row.team_members == "张三、李四"

    card = client.get(f"/api/resources/{rid}", headers=_login(client, seeded))
    assert card.json()["authorization_state"] == "confirmed", "卡片上看不到授权状态"


def test_official_notice_creates_notice_row(client, db, seeded):
    """官方通知 → resource_official_notices。"""
    r = _create(
        client,
        seeded,
        role="admin", resource_type="official_notice",
        title="关于期末考试安排",
        body="通知正文",
        publisher_org="教务处",
        importance="high",
        pinned=True,
    )
    assert r.status_code == 201, r.text
    rid = r.json()["resource_id"]

    row = db.execute(
        select(ResourceOfficialNotice).where(ResourceOfficialNotice.resource_id == rid)
    ).scalar_one_or_none()
    assert row is not None, "resource_official_notices 里没有这一行"
    assert row.publisher_org == "教务处"
    assert row.importance == "high"
    assert row.pinned is True


def test_note_creates_note_row_not_case_row(client, db, seeded):
    """笔记 → resource_notes，且**不会**误建案例行（早前按 body 建表会串）。"""
    r = _create(client, seeded, resource_type="platform_note", title="一篇笔记", body="正文")
    assert r.status_code == 201, r.text
    rid = r.json()["resource_id"]

    note = db.execute(
        select(ResourceNote).where(ResourceNote.resource_id == rid)
    ).scalar_one_or_none()
    assert note is not None, "笔记没有建 resource_notes 行"

    case = db.execute(
        select(ResourceProjectCase).where(ResourceProjectCase.resource_id == rid)
    ).scalar_one_or_none()
    assert case is None, "笔记被误建成了案例行"


def test_external_resource_creates_external_row(client, db, seeded):
    """外部资源 → resource_external_links。"""
    r = _create(
        client,
        seeded,
        resource_type="external_resource",
        title="ESP-IDF 编程指南",
        url="https://docs.espressif.com",
        source_platform="Espressif",
    )
    assert r.status_code == 201, r.text
    rid = r.json()["resource_id"]
    row = db.execute(
        select(ResourceExternal).where(ResourceExternal.resource_id == rid)
    ).scalar_one_or_none()
    assert row is not None, "外部资源没有建 resource_external_links 行"
    assert row.url == "https://docs.espressif.com"


def test_competition_does_not_create_external_row(client, db, seeded):
    """竞赛带 url 也不该被塞进外链表（那是串表）。"""
    r = _create(
        client,
        seeded,
        resource_type="competition",
        title="带链接的竞赛",
        url="https://contest.example.edu",
        organizer="某组委会",
    )
    assert r.status_code == 201, r.text
    rid = r.json()["resource_id"]
    ext = db.execute(
        select(ResourceExternal).where(ResourceExternal.resource_id == rid)
    ).scalar_one_or_none()
    assert ext is None, "竞赛被误建成了外部链接行"


# ═════════════════════════════════════════════════════════════
# ② license_code 必须是受控词表
# ═════════════════════════════════════════════════════════════
def test_invalid_license_code_is_rejected_with_readable_reason(client, db, seeded):
    """自由文本许可 → 422，且理由要能直接显示。"""
    r = _create(client, seeded, license_code="仅供学习参考，未经许可不得转载")
    assert r.status_code == 422, f"自由文本许可被接受：HTTP {r.status_code}"
    assert "许可" in r.text, f"错误理由没提到许可：{r.text[:200]}"


def test_overlong_license_code_does_not_500(client, db, seeded):
    """超长许可曾经直接 500（列是 varchar(32) + 严格模式）。

    现在应该在入参层就被拒 —— 422，不是 500。
    """
    r = _create(client, seeded, license_code="x" * 200)
    assert r.status_code == 422, f"超长许可返回了 {r.status_code}（应为 422，而不是 500）"


def test_valid_licenses_are_accepted(client, db, seeded):
    """受控词表里的值都该被接受。"""
    for code in (
        "all_rights_reserved",
        "view_only",
        "allow_share_with_attribution",
        "allow_derivatives",
        "custom",
    ):
        r = _create(client, seeded, license_code=code, title=f"许可测试 {code}")
        assert r.status_code == 201, f"许可 {code} 被拒：{r.status_code} {r.text[:120]}"


def test_invalid_resource_type_is_rejected(client, db, seeded):
    """未知的内容类型 → 422，理由可读。"""
    r = _create(client, seeded, resource_type="unknown_kind")
    assert r.status_code == 422, f"未知类型被接受：HTTP {r.status_code}"
    assert "内容类型" in r.text, f"错误理由没提到内容类型：{r.text[:200]}"


# ═════════════════════════════════════════════════════════════
# ③ 分类真的进 category_id（不再降级成标签）
# ═════════════════════════════════════════════════════════════
def test_category_goes_to_category_id_not_just_tag(client, db, seeded):
    """分类应落到 resources.category_id，而不是只当标签。"""
    r = _create(client, seeded, category_id="cat_algorithms", title="分类测试")
    assert r.status_code == 201, r.text
    rid = r.json()["resource_id"]
    row = db.execute(select(Resource).where(Resource.id == rid)).scalar_one_or_none()
    assert row is not None
    assert row.category_id == "cat_algorithms", (
        f"category_id 没写进去（实际 {row.category_id!r}）"
    )
