"""R05 遗留：注册协议版本记录。

此前注册只校验 `agreement=True`、**没记同意了哪一版** —— 协议改版后无法证明
用户同意的是旧版还是新版，发布时也答不出「用户同意的是哪一版协议」。
现在按 (user_id, version) 记录，改版后保留历史。
"""

from __future__ import annotations

import uuid

from sqlalchemy import select

from app.core.config import get_settings
from app.models.agreement import UserAgreement
from app.models.users import User


def _register(client, **overrides):
    payload = {
        "email": f"agree_{uuid.uuid4().hex[:8]}@campus.test",
        "display_name": "协议同学",
        "password": "campus2026",
        "agreement": True,
    }
    payload.update(overrides)
    return client.post("/api/auth/register", json=payload)


def test_register_records_current_agreement_version(client, db):
    """注册时记录当前协议版本（谁、何时、哪一版）。"""
    r = _register(client)
    assert r.status_code == 201, r.text
    uid = r.json()["user_id"]

    rows = db.execute(
        select(UserAgreement).where(UserAgreement.user_id == uid)
    ).scalars().all()
    assert [x.version for x in rows] == [get_settings().agreement_version]
    assert rows[0].agreed_at is not None


def test_register_with_explicit_current_version_is_accepted(client, db):
    r = _register(client, agreement_version=get_settings().agreement_version)
    assert r.status_code == 201, r.text


def test_register_with_stale_version_is_rejected(client, db):
    """用户看到的是旧版协议（版本号对不上）→ 拒绝注册，且不建账号。"""
    email = f"stale_{uuid.uuid4().hex[:8]}@campus.test"
    r = _register(client, email=email, agreement_version="v0-old")
    assert r.status_code == 409, r.text
    assert "协议已更新" in r.json()["detail"]
    assert db.query(User).filter(User.email == email).first() is None, "版本不符不应建账号"


def test_agreement_endpoint_returns_current_version(client):
    r = client.get("/api/auth/agreement")
    assert r.status_code == 200, r.text
    assert r.json()["version"] == get_settings().agreement_version


def test_logged_in_user_can_accept_current_agreement_idempotently(client, db):
    """已登录用户确认当前协议：首次写入，重复确认不产生第二条。"""
    reg = _register(client)
    assert reg.status_code == 201, reg.text
    token = reg.json()["access_token"]
    uid = reg.json()["user_id"]
    headers = {"Authorization": f"Bearer {token}"}

    # 注册时已有当前版本记录；先删掉，模拟「改版后重新确认」的场景
    db.query(UserAgreement).filter(UserAgreement.user_id == uid).delete()
    db.commit()

    first = client.post("/api/auth/agreement", headers=headers)
    assert first.status_code == 200, first.text
    assert first.json()["version"] == get_settings().agreement_version
    assert first.json()["already"] is False

    second = client.post("/api/auth/agreement", headers=headers)
    assert second.status_code == 200, second.text
    assert second.json()["already"] is True

    rows = db.execute(
        select(UserAgreement).where(
            UserAgreement.user_id == uid,
            UserAgreement.version == get_settings().agreement_version,
        )
    ).scalars().all()
    assert len(rows) == 1, f"同一版本只应有一条记录，实际 {len(rows)}"


def test_accept_agreement_rejects_stale_version_and_requires_login(client):
    anon = client.post("/api/auth/agreement")
    assert anon.status_code == 401, anon.text

    reg = _register(client)
    token = reg.json()["access_token"]
    stale = client.post(
        "/api/auth/agreement",
        headers={"Authorization": f"Bearer {token}"},
        json={"version": "v0-old"},
    )
    assert stale.status_code == 409, stale.text


def test_agreement_version_is_configurable(monkeypatch):
    """改版只需改配置：AGREEMENT_VERSION 改了，接口就报新版本。"""
    from app.api.v1.auth import current_agreement

    s = get_settings()
    monkeypatch.setattr(s, "agreement_version", "v2-2027")
    assert current_agreement()["version"] == "v2-2027"
