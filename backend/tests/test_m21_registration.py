"""开放注册：注册开关、策略接口与「注册即学生」边界。"""

from __future__ import annotations

import re
import uuid

from app.core.config import get_settings
from app.services import email_service


def _email(prefix: str = "newuser") -> str:
    return f"{prefix}_{uuid.uuid4().hex[:8]}@example.org"


def test_registration_policy_reflects_switch(client, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "app_env", "production")
    monkeypatch.setattr(settings, "allow_self_registration", False)
    closed = client.get("/api/auth/registration-policy")
    assert closed.status_code == 200
    assert closed.json()["enabled"] is False
    assert closed.json()["roles"] == []

    monkeypatch.setattr(settings, "allow_self_registration", True)
    opened = client.get("/api/auth/registration-policy")
    assert opened.status_code == 200
    assert opened.json()["enabled"] is True
    assert opened.json()["roles"] == ["student"]


def test_production_registration_requires_switch(client, seeded, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "app_env", "production")
    monkeypatch.setattr(settings, "allow_self_registration", False)
    payload = {
        "email": _email(),
        "display_name": "新同学",
        "password": "TestPass1234",
        "agreement": True,
    }
    blocked = client.post("/api/auth/register", json=payload)
    assert blocked.status_code == 403
    assert "暂不开放自行注册" in blocked.json()["detail"]


def test_production_registration_open_creates_student_and_can_login(client, seeded, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "app_env", "production")
    monkeypatch.setattr(settings, "allow_self_registration", True)
    monkeypatch.setattr(settings, "allow_seed_accounts", False)
    monkeypatch.setattr(settings, "campus_user_ids", "")

    email = _email("studentnew")
    captured = {}

    def fake_send(to_email, subject, body, _settings):
        captured["body"] = body

    monkeypatch.setattr(email_service, "_send_mail", fake_send)
    monkeypatch.setattr(settings, "smtp_password", "test-smtp-token")
    monkeypatch.setattr(settings, "mail_from_email", "no-reply@example.org")
    sent = client.post("/api/auth/email-code", json={"email": email})
    assert sent.status_code == 200, sent.text
    code = re.search(r"\b(\d{6})\b", captured["body"]).group(1)

    payload = {
        "email": email,
        "display_name": "新注册同学",
        "password": "TestPass1234",
        "agreement": True,
        "agreement_version": settings.agreement_version,
        "email_code": code,
        # 前端尝试注入角色不应生效
        "role": "admin",
    }
    created = client.post("/api/auth/register", json=payload)
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["role_codes"] == ["student"]

    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {body['access_token']}"})
    assert me.status_code == 200, me.text
    assert me.json()["role_codes"] == ["student"]

    login = client.post("/api/auth/login", json={"account": email, "password": "TestPass1234"})
    assert login.status_code == 200, login.text
    assert login.json()["role_codes"] == ["student"]


def test_production_check_warns_when_self_registration_open():
    from scripts.check_production_ready import check_settings

    s = get_settings().model_copy(
        update={
            "app_env": "production",
            "debug": False,
            "secret_key": "k" * 48,
            "cors_origins": "https://campus.example.edu",
            "campus_user_ids": "u_2025001",
            "allow_seed_accounts": False,
            "allow_self_registration": True,
            "rate_limit_enabled": True,
            "enable_private_network": False,
        }
    )
    findings = check_settings(s)
    assert any(f.code == "ALLOW_SELF_REGISTRATION" and f.level == "warn" for f in findings)
