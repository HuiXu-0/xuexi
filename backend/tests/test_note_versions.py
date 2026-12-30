"""笔记双版本（批次 3 · 安全修订）：T06 / T07 的接口级验收。

- 已发布第 1 版后保存第 2 版：读者从原链接、收藏、搜索仍看到第 1 版，排序时间不变；
- 第 2 版送审/退回：只影响该修订，已发布版继续展示；
- 第 2 版通过：同一地址展示第 2 版，收藏与链接无需重建；
- 撤回后立即不可访问，在途审核不能再把旧版本放出来；
- 收窄受众立即生效，扩大受众必须审核；
- 旧库迁移只为「确认已发布」的笔记建立发布指向。
"""

from __future__ import annotations

import uuid
from datetime import datetime

import pytest
from sqlalchemy import select

from app.models.resources import Resource, ResourceNote, ResourceNoteVersion
from app.services import agent_llm
from app.services import note_version_service


def _login(client, seeded, role: str = "student") -> dict:
    r = client.post(
        "/api/auth/login",
        json={"account": role, "password": seeded["password"]},
    )
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _set_decision(monkeypatch, recommendation: str) -> None:
    monkeypatch.setattr(
        agent_llm,
        "analyze_content",
        lambda *a, **kw: {"recommendation": recommendation, "risk_level": "low", "reasoning": "ok"},
    )


def _create_note(client, headers, title="版本笔记", body="第1版正文", **extra) -> str:
    payload = {
        "resource_type": "platform_note",
        "title": title,
        "summary": "摘要",
        "body": body,
        "visibility": "campus",
        "license_code": "all_rights_reserved",
    }
    payload.update(extra)
    r = client.post("/api/resources", headers=headers, json=payload)
    assert r.status_code == 201, r.text
    return r.json()["resource_id"]


def _check(client, headers, rid: str, version: int):
    return client.post(
        "/api/moderation/check",
        headers=headers,
        json={
            "content_type": "platform_note",
            "content_id": rid,
            "content_version": version,
        },
    )


def _patch(client, headers, rid: str, *, base_version: int, body: str, visibility="campus", title=None, summary=None):
    r = client.patch(
        f"/api/resources/{rid}/note",
        headers=headers,
        json={
            "base_version": base_version,
            "title": title or "版本笔记",
            "summary": summary or "摘要",
            "body": body,
            "visibility": visibility,
            "license_code": "all_rights_reserved",
        },
    )
    return r


def _publish_via_review(client, student, admin, rid, version, body_label="", snapshot_body=None):
    """送审 → 管理员通过。返回案件编号。"""
    checked = _check(client, student, rid, version)
    assert checked.status_code == 200, checked.text
    data = checked.json()["data"]
    case_id = data["case_id"]
    if data.get("case_status") == "pending_human_review":
        reviewed = client.post(
            f"/api/moderation/cases/{case_id}/review",
            headers=admin,
            json={"action": "approve", "reason": f"复核通过{body_label}"},
        )
        assert reviewed.status_code == 200, reviewed.text
    return case_id


def _read_card(client, headers, rid: str):
    return client.get(f"/api/resources/{rid}", headers=headers)


# ══════════════════════════════════════════════════════════════
# T06 主流程
# ══════════════════════════════════════════════════════════════
def test_t06_published_version_survives_revision_return_and_republish(client, db, seeded, monkeypatch):
    _set_decision(monkeypatch, "allow")
    student = _login(client, seeded, "student")
    admin = _login(client, seeded, "admin")
    teacher = _login(client, seeded, "teacher")

    rid = _create_note(client, student, title="电路实验笔记", body="第1版正文-独有内容")
    _publish_via_review(client, student, admin, rid, 1)

    db.expire_all()
    row = db.get(Resource, rid)
    assert row.status == "published" and row.published_version == 1
    published_at_v1 = row.published_at
    assert published_at_v1 is not None

    # 读者收藏第 1 版
    assert client.put(f"/api/resources/saved/{rid}", headers=teacher).status_code == 200
    assert _read_card(client, teacher, rid).json()["body"] == "第1版正文-独有内容"

    # 保存第 2 版（只写工作稿）
    _set_decision(monkeypatch, "review")
    edited = _patch(client, student, rid, base_version=1, body="第2版正文-修改稿")
    assert edited.status_code == 200, edited.text
    card = edited.json()
    assert card["published_version"] == 1
    assert card["has_unpublished_changes"] is True
    assert card["status"] == "draft"
    assert card["body"] == "第2版正文-修改稿"

    # 读者仍然看到第 1 版：原链接、收藏、列表都不变；排序时间不变
    db.expire_all()
    row = db.get(Resource, rid)
    assert row.title == "电路实验笔记" and row.status == "published"
    assert row.published_at == published_at_v1
    reader_card = _read_card(client, teacher, rid).json()
    assert reader_card["body"] == "第1版正文-独有内容"
    saved = client.get("/api/resources/saved", headers=teacher).json()["items"]
    saved_item = [i for i in saved if i["resource_id"] == rid][0]
    assert saved_item["body"] == "第1版正文-独有内容"
    listed = client.get("/api/resources?resource_type=platform_note&scope=published&limit=50", headers=teacher).json()
    listed_item = [i for i in listed["items"] if i["resource_id"] == rid]
    if listed_item:
        assert listed_item[0]["body"] == "第1版正文-独有内容"

    # 作者「我的笔记」看到的是工作稿
    mine = client.get("/api/resources?resource_type=platform_note&scope=mine&limit=50", headers=student).json()
    mine_item = [i for i in mine["items"] if i["resource_id"] == rid][0]
    assert mine_item["body"] == "第2版正文-修改稿"
    assert mine_item["status"] == "draft" and mine_item["has_unpublished_changes"] is True

    # 送审第 2 版 → 人工复核中，读者仍读第 1 版
    checked = _check(client, student, rid, 2)
    assert checked.status_code == 200, checked.text
    case_v2 = checked.json()["data"]["case_id"]
    assert checked.json()["data"]["case_status"] == "pending_human_review"
    assert _read_card(client, teacher, rid).json()["body"] == "第1版正文-独有内容"

    # 退回第 2 版：只影响该修订，已发布版继续展示
    returned = client.post(
        f"/api/moderation/cases/{case_v2}/review",
        headers=admin,
        json={"action": "return", "reason": "请补充实验步骤"},
    )
    assert returned.status_code == 200, returned.text
    db.expire_all()
    row = db.get(Resource, rid)
    assert row.status == "published" and row.published_version == 1
    assert _read_card(client, teacher, rid).json()["body"] == "第1版正文-独有内容"
    v2 = note_version_service.get_version(db, rid, 2)
    assert v2.state == "returned"

    # 修改后保存第 3 版并送审通过
    v3_saved = _patch(client, student, rid, base_version=2, body="第3版正文-补充了步骤")
    assert v3_saved.status_code == 200, v3_saved.text
    _set_decision(monkeypatch, "review")
    checked3 = _check(client, student, rid, 3)
    assert checked3.status_code == 200, checked3.text
    case_v3 = checked3.json()["data"]["case_id"]
    approved = client.post(
        f"/api/moderation/cases/{case_v3}/review",
        headers=admin,
        json={"action": "approve", "reason": "补充完整"},
    )
    assert approved.status_code == 200, approved.text

    # 同一地址展示第 3 版；收藏与链接不变
    latest = _read_card(client, teacher, rid).json()
    assert latest["body"] == "第3版正文-补充了步骤"
    db.expire_all()
    row = db.get(Resource, rid)
    assert row.published_version == 3 and row.status == "published"
    assert row.note.body == "第3版正文-补充了步骤"
    assert note_version_service.get_version(db, rid, 1).state == "superseded"
    assert note_version_service.get_version(db, rid, 3).state == "published"
    saved = client.get("/api/resources/saved", headers=teacher).json()["items"]
    assert [i for i in saved if i["resource_id"] == rid][0]["body"] == "第3版正文-补充了步骤"

    # 作者撤回：读者立即不可访问（原链接、收藏、列表）
    withdrawn = client.post(f"/api/resources/{rid}/withdraw", headers=student)
    assert withdrawn.status_code == 200, withdrawn.text
    assert _read_card(client, teacher, rid).status_code == 404
    assert client.get("/api/resources/saved", headers=teacher).json()["items"] == []
    db.expire_all()
    row = db.get(Resource, rid)
    assert row.status == "hidden" and row.published_version is None
    assert note_version_service.get_version(db, rid, 3).state == "withdrawn"


def test_t07_old_review_cannot_publish_newer_draft(client, db, seeded, monkeypatch):
    """审核员手里的旧任务不能发布作者后来改的新稿。"""
    _set_decision(monkeypatch, "allow")
    student = _login(client, seeded, "student")
    admin = _login(client, seeded, "admin")
    teacher = _login(client, seeded, "teacher")

    rid = _create_note(client, student, title="并发笔记", body="已发布的第一版")
    _publish_via_review(client, student, admin, rid, 1)

    # 第 2 版送审（人工复核）：先保存修订稿再送审
    _set_decision(monkeypatch, "review")
    saved_v2 = _patch(client, student, rid, base_version=1, body="准备发布的第2版")
    assert saved_v2.status_code == 200, saved_v2.text
    checked = _check(client, student, rid, 2)
    assert checked.status_code == 200, checked.text
    case_v2 = checked.json()["data"]["case_id"]

    # 作者在等待期间继续改出第 3 版
    edited = _patch(client, student, rid, base_version=2, body="未送审的第3版草稿")
    assert edited.status_code == 200, edited.text
    assert edited.json()["working_version"] == 3

    # 管理员批准第 2 版案件：内容已变化（版本不匹配）→ 409，且不发布未送审的第 3 版
    stale = client.post(
        f"/api/moderation/cases/{case_v2}/review",
        headers=admin,
        json={"action": "approve", "reason": "旧任务通过"},
    )
    assert stale.status_code == 409, stale.text
    db.expire_all()
    row = db.get(Resource, rid)
    assert row.status == "published" and row.published_version == 1
    assert row.note.body == "已发布的第一版"
    assert _read_card(client, teacher, rid).json()["body"] == "已发布的第一版"


def test_visibility_narrowing_is_immediate_and_widening_needs_review(client, db, seeded, monkeypatch):
    """收窄受众立即限制在读；扩大受众只进修订稿，审核通过才生效。"""
    _set_decision(monkeypatch, "allow")
    student = _login(client, seeded, "student")
    admin = _login(client, seeded, "admin")
    teacher = _login(client, seeded, "teacher")

    rid = _create_note(client, student, title="受众范围笔记", body="校内可见正文", visibility="campus")
    _publish_via_review(client, student, admin, rid, 1)
    assert _read_card(client, teacher, rid).status_code == 200

    # 收窄为仅自己可见：立即生效（读者 404）
    narrowed = _patch(client, student, rid, base_version=1, body="校内可见正文", visibility="private")
    assert narrowed.status_code == 200, narrowed.text
    assert _read_card(client, teacher, rid).status_code == 404
    db.expire_all()
    assert db.get(Resource, rid).visibility == "private"

    # 扩大为公开：只写进修订稿，读者仍不可见（等待审核）
    widened = _patch(client, student, rid, base_version=2, body="准备公开的正文", visibility="public")
    assert widened.status_code == 200, widened.text
    assert _read_card(client, teacher, rid).status_code == 404
    db.expire_all()
    assert db.get(Resource, rid).visibility == "private"

    # 审核通过后（第 3 版）受众扩大生效
    _set_decision(monkeypatch, "allow")
    _publish_via_review(client, student, admin, rid, 3)
    db.expire_all()
    row = db.get(Resource, rid)
    assert row.visibility == "public" and row.published_version == 3
    assert _read_card(client, teacher, rid).json()["body"] == "准备公开的正文"


def test_legacy_backfill_only_marks_confirmed_published_notes(client, db, seeded):
    """旧库回填：只为确认已发布的笔记建立发布指向，不推测恢复其他状态。"""
    now = datetime.now()
    author = "u_student"
    published_id = f"res_legacy_pub_{uuid.uuid4().hex[:6]}"
    draft_id = f"res_legacy_draft_{uuid.uuid4().hex[:6]}"
    for rid, status in ((published_id, "published"), (draft_id, "draft")):
        db.add(
            Resource(
                id=rid,
                resource_type="platform_note",
                title=f"旧笔记-{status}",
                summary="旧摘要",
                status=status,
                visibility="campus",
                license_code="all_rights_reserved",
                source_type="student",
                author_id=author,
                created_by=author,
                version=4,
                published_at=now if status == "published" else None,
                created_at=now,
                updated_at=now,
            )
        )
        db.add(ResourceNote(resource_id=rid, body=f"旧正文-{status}"))
    db.commit()

    count = note_version_service.backfill_published_pointers(db)
    assert count >= 1

    db.expire_all()
    pub = db.get(Resource, published_id)
    assert pub.published_version == 4
    row = note_version_service.get_version(db, published_id, 4)
    assert row is not None and row.state == "published" and row.body == "旧正文-published"

    draft = db.get(Resource, draft_id)
    assert draft.published_version is None
    assert note_version_service.get_version(db, draft_id, 4) is None
    # 重复执行幂等
    before = db.execute(select(ResourceNoteVersion).where(ResourceNoteVersion.resource_id == published_id)).scalars().all()
    note_version_service.backfill_published_pointers(db)
    after = db.execute(select(ResourceNoteVersion).where(ResourceNoteVersion.resource_id == published_id)).scalars().all()
    assert len(before) == len(after) == 1


def test_withdraw_prevents_inflight_revision_from_reappearing(client, db, seeded, monkeypatch):
    """撤回优先于在途审核：撤回后旧案件通过也不能把内容放出来。"""
    _set_decision(monkeypatch, "allow")
    student = _login(client, seeded, "student")
    admin = _login(client, seeded, "admin")
    teacher = _login(client, seeded, "teacher")

    rid = _create_note(client, student, title="撤回笔记", body="第1版")
    _publish_via_review(client, student, admin, rid, 1)
    _set_decision(monkeypatch, "review")
    saved_v2 = _patch(client, student, rid, base_version=1, body="在途修订稿")
    assert saved_v2.status_code == 200, saved_v2.text
    checked = _check(client, student, rid, 2)
    assert checked.status_code == 200, checked.text
    case_v2 = checked.json()["data"]["case_id"]

    assert client.post(f"/api/resources/{rid}/withdraw", headers=student).status_code == 200
    assert _read_card(client, teacher, rid).status_code == 404

    approve = client.post(
        f"/api/moderation/cases/{case_v2}/review",
        headers=admin,
        json={"action": "approve", "reason": "通过在途版本"},
    )
    assert approve.status_code == 409, approve.text
    assert _read_card(client, teacher, rid).status_code == 404
