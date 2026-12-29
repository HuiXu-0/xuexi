"""邮箱验证码：发送、频率限制、错误次数、过期、一次性使用与注册联动。"""

from __future__ import annotations

import re
import uuid
from datetime import datetime, timedelta

from app.core.config import get_settings
from app.models.email_verification import EmailVerificationCode
from app.services import email_service
from app.services import registration_service as reg


def _email() -> str:
    return f"verify_{uuid.uuid4().hex[:8]}@example.org"


def _enable_mail(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "smtp_password", "test-smtp-token")
    monkeypatch.setattr(settings, "mail_from_email", "no-reply@example.org")
    monkeypatch.setattr(settings, "turnstile_secret_key", "")
    monkeypatch.setattr(settings, "smtp_host", "smtp.mx.cloudflare.net")
    monkeypatch.setattr(settings, "smtp_port", 465)
    monkeypatch.setattr(settings, "smtp_username", "api_token")
    return settings


def test_email_code_send_and_register_requires_code(client, db, monkeypatch):
    settings = _enable_mail(monkeypatch)
    monkeypatch.setattr(settings, "app_env", "production")
    monkeypatch.setattr(settings, "allow_self_registration", True)
    captured = {}

    def fake_send(to_email, subject, body, _settings):
        captured["to"] = to_email
        captured["subject"] = subject
        captured["body"] = body

    monkeypatch.setattr(email_service, "_send_mail", fake_send)
    email = _email()

    sent = client.post("/api/auth/email-code", json={"email": email})
    assert sent.status_code == 200, sent.text
    assert sent.json()["cooldown_seconds"] == settings.email_code_cooldown_seconds
    assert captured["to"] == email
    assert "验证码" in captured["subject"]
    code = re.search(r"\b(\d{6})\b", captured["body"]).group(1)
    assert "dev_code" not in sent.json()

    base = {
        "email": email,
        "display_name": "验证码同学",
        "password": "TestPass1234",
        "agreement": True,
    }
    missing = client.post("/api/auth/register", json=base)
    assert missing.status_code == 422

    wrong = client.post("/api/auth/register", json={**base, "email_code": "000000" if code != "000000" else "111111"})
    assert wrong.status_code == 422

    ok = client.post("/api/auth/register", json={**base, "email_code": code})
    assert ok.status_code == 201, ok.text
    assert ok.json()["role_codes"] == ["student"]

    # 验证码单次使用：同一验证码不能注册第二个账号
    again = client.post(
        "/api/auth/register",
        json={**base, "email": _email(), "email_code": code},
    )
    assert again.status_code == 422


def test_email_code_resend_cooldown_and_existing_email(client, monkeypatch, seeded):
    settings = _enable_mail(monkeypatch)
    monkeypatch.setattr(settings, "app_env", "production")
    monkeypatch.setattr(settings, "allow_self_registration", True)
    monkeypatch.setattr(email_service, "_send_mail", lambda *a, **k: None)

    email = _email()
    first = client.post("/api/auth/email-code", json={"email": email})
    assert first.status_code == 200, first.text
    second = client.post("/api/auth/email-code", json={"email": email})
    assert second.status_code == 429
    assert second.headers.get("retry-after")

    taken = client.post("/api/auth/email-code", json={"email": "student@campus.test"})
    # 种子账号 email 已存在 → 409（注意这里 email_taken 直接查库）
    assert taken.status_code == 409


def test_email_code_attempts_limit_and_expiry(client, db, monkeypatch):
    settings = _enable_mail(monkeypatch)
    monkeypatch.setattr(settings, "app_env", "production")
    monkeypatch.setattr(settings, "allow_self_registration", True)
    monkeypatch.setattr(email_service, "_send_mail", lambda *a, **k: None)
    email = _email()
    assert client.post("/api/auth/email-code", json={"email": email}).status_code == 200

    for _ in range(settings.email_code_max_attempts):
        try:
            email_service.verify_registration_code(db, email=email, code="999999")
        except email_service.EmailCodeInvalid:
            pass
    try:
        email_service.verify_registration_code(db, email=email, code="999999")
        raise AssertionError("超过错误次数后应拒绝")
    except email_service.EmailCodeInvalid as exc:
        assert "次数过多" in str(exc)

    # 过期验证码
    email2 = _email()
    assert client.post("/api/auth/email-code", json={"email": email2}).status_code == 200
    row = (
        db.query(EmailVerificationCode)
        .filter(EmailVerificationCode.email == email2)
        .order_by(EmailVerificationCode.created_at.desc())
        .first()
    )
    row.expires_at = datetime.now() - timedelta(minutes=1)
    db.commit()
    try:
        email_service.verify_registration_code(db, email=email2, code="123456")
        raise AssertionError("过期验证码应被拒绝")
    except email_service.EmailCodeInvalid as exc:
        assert "过期" in str(exc)


def test_turnstile_required_when_configured(client, monkeypatch):
    settings = _enable_mail(monkeypatch)
    monkeypatch.setattr(settings, "app_env", "production")
    monkeypatch.setattr(settings, "allow_self_registration", True)
    monkeypatch.setattr(settings, "turnstile_secret_key", "secret-test")
    monkeypatch.setattr(settings, "turnstile_site_key", "site-test")
    monkeypatch.setattr(email_service, "_send_mail", lambda *a, **k: None)

    policy = client.get("/api/auth/registration-policy")
    assert policy.json()["turnstile_site_key"] == "site-test"

    no_token = client.post("/api/auth/email-code", json={"email": _email()})
    assert no_token.status_code == 400

    class _Resp:
        def json(self):
            return {"success": True, "action": "register_email_code"}

    monkeypatch.setattr(email_service.httpx, "post", lambda *a, **k: _Resp())
    with_token = client.post(
        "/api/auth/email-code", json={"email": _email(), "turnstile_token": "tok"}
    )
    assert with_token.status_code == 200, with_token.text

    # action 不匹配的 token 不能用于发送验证码
    class _WrongAction:
        def json(self):
            return {"success": True, "action": "other_form"}

    monkeypatch.setattr(email_service.httpx, "post", lambda *a, **k: _WrongAction())
    wrong = client.post(
        "/api/auth/email-code", json={"email": _email(), "turnstile_token": "tok"}
    )
    assert wrong.status_code == 400


def test_local_mode_returns_dev_code_when_smtp_missing(client, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "app_env", "development")
    monkeypatch.setattr(settings, "smtp_password", "")
    monkeypatch.setattr(settings, "mail_from_email", "")
    res = client.post("/api/auth/email-code", json={"email": _email()})
    assert res.status_code == 200, res.text
    assert re.fullmatch(r"\d{6}", res.json().get("dev_code", ""))
