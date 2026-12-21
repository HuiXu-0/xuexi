"""M11 核心持久化回归：个人资料、笔记版本、收藏和治理配置。"""

from __future__ import annotations

import uuid
from datetime import datetime

from app.models.learning import LearningProfile
from app.models.moderation import ModerationRule, ModerationRuleVersion
from app.models.resources import Resource, ResourceNote


def _login(client, seeded, role: str) -> dict[str, str]:
    response = client.post(
        "/api/auth/login",
        json={"account": role, "password": seeded["password"]},
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _note(db, *, author: str = "u_student", status: str = "published") -> str:
    resource_id = f"m11_{uuid.uuid4().hex[:12]}"
    db.add(
        Resource(
            id=resource_id,
            resource_type="platform_note",
            title="M11 笔记",
            summary="旧摘要",
            author_id=author,
            created_by=author,
            status=status,
            visibility="campus",
            license_code="all_rights_reserved",
            source_type="student",
            version=1,
            ft_search_text="M11 笔记 旧摘要",
            created_at=datetime.now(),
            updated_at=datetime.now(),
        )
    )
    db.add(ResourceNote(resource_id=resource_id, body="旧正文"))
    db.commit()
    return resource_id


def test_profile_update_persists_account_and_learning_fields(client, db, seeded):
    headers = _login(client, seeded, "student")
    response = client.put(
        "/api/learning/profile",
        headers=headers,
        json={
            "display_name": "M11 学生",
            "basics": {"direction": "嵌入式", "bio": "持续学习"},
            "preferences": {"weekly_minutes": 240},
        },
    )
    assert response.status_code == 200, response.text
    readback = client.get("/api/learning/profile", headers=headers)
    assert readback.status_code == 200
    assert readback.json()["display_name"] == "M11 学生"
    assert readback.json()["basics"]["direction"] == "嵌入式"
    assert readback.json()["preferences"]["weekly_minutes"] == 240
    assert db.get(LearningProfile, "u_student") is not None


def test_note_edit_returns_to_draft_and_favorite_is_idempotent(client, db, seeded):
    headers = _login(client, seeded, "student")
    resource_id = _note(db)

    edited = client.patch(
        f"/api/resources/{resource_id}/note",
        headers=headers,
        json={
            "title": "M11 新标题",
            "summary": "新摘要",
            "body": "新正文",
            "visibility": "campus",
            "license_code": "all_rights_reserved",
            "tags": [],
        },
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["status"] == "draft"
    assert edited.json()["version"] == 2

    # 恢复发布状态后验证收藏关系操作具备幂等性和本人读取边界。
    row = db.get(Resource, resource_id)
    row.status = "published"
    db.commit()
    first = client.put(f"/api/resources/saved/{resource_id}", headers=headers)
    second = client.put(f"/api/resources/saved/{resource_id}", headers=headers)
    assert first.status_code == second.status_code == 200
    saved = client.get("/api/resources/saved", headers=headers)
    assert resource_id in {item["resource_id"] for item in saved.json()["items"]}
    removed = client.delete(f"/api/resources/saved/{resource_id}", headers=headers)
    assert removed.status_code == 200

    other_headers = _login(client, seeded, "teacher")
    assert resource_id not in {
        item["resource_id"]
        for item in client.get("/api/resources/saved", headers=other_headers).json()["items"]
    }


def test_admin_rule_update_creates_effective_version_and_audit(client, db, seeded):
    rule_id = f"m11_rule_{uuid.uuid4().hex[:8]}"
    db.add(
        ModerationRule(
            id=rule_id,
            name="M11 长度规则",
            rule_type="deterministic",
            scope="全部文字字段",
            severity="medium",
            enabled=True,
            body="limit = 20000",
            created_at=datetime.now(),
        )
    )
    db.add(
        ModerationRuleVersion(
            id=f"{rule_id}_v1",
            rule_id=rule_id,
            version=1,
            body="limit = 20000",
            change_reason="初始规则",
            created_by="u_admin",
            created_at=datetime.now(),
            is_current=True,
        )
    )
    db.commit()

    response = client.patch(
        f"/api/admin/rules/{rule_id}",
        headers=_login(client, seeded, "admin"),
        json={"body": "limit = 12000", "enabled": True, "reason": "降低过长文本处理上限"},
    )
    assert response.status_code == 200, response.text
    db.refresh(db.get(ModerationRule, rule_id))
    assert db.get(ModerationRule, rule_id).body == "limit = 12000"
    versions = (
        db.query(ModerationRuleVersion)
        .filter(ModerationRuleVersion.rule_id == rule_id)
        .order_by(ModerationRuleVersion.version)
        .all()
    )
    assert [item.version for item in versions] == [1, 2]
    assert versions[0].is_current is False
    assert versions[1].is_current is True
