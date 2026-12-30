"""环境能力开关接口（批次 1）。"""

from __future__ import annotations

from app.core.config import get_settings


def test_features_api_defaults_follow_environment(client, monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "app_env", "production")
    monkeypatch.setattr(s, "allow_self_registration", False)
    monkeypatch.setattr(s, "allow_seed_accounts", False)
    r = client.get("/api/config/features")
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["self_registration"] is False
    assert data["show_demo_accounts"] is False
    assert data["forum_posting"] is False
    assert data["case_submission"] is False
    assert data["competition_submission"] is False
    assert data["case_recommendation"] is False
    assert data["admin_ops"] is False


def test_features_api_reflects_preview_flags(client, monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "app_env", "production")
    monkeypatch.setattr(s, "allow_self_registration", True)
    monkeypatch.setattr(s, "allow_seed_accounts", True)
    data = client.get("/api/config/features").json()
    assert data["self_registration"] is True
    assert data["show_demo_accounts"] is True
    # 非本地环境仍不开放暂缓写入
    assert data["forum_posting"] is False
    assert data["case_submission"] is False


def test_features_api_local_mode_opens_all(client, monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "app_env", "development")
    data = client.get("/api/config/features").json()
    assert data["self_registration"] is True
    assert data["forum_posting"] is True
    assert data["case_submission"] is True
    assert data["competition_submission"] is True
    assert data["case_recommendation"] is True
    assert data["admin_ops"] is True
