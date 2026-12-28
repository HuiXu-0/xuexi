"""M18 生产保障：限流、请求日志、就绪探针、数据库迁移、生产就绪检查。"""

from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text

from app.core.logging import JsonFormatter
from app.core.rate_limit import limiter
from app.main import app as main_app
from app.main import settings as app_settings


@pytest.fixture(autouse=True)
def _reset_limiter():
    limiter.reset()
    yield
    limiter.reset()


# ══════════════════════════════════════════════════════════════
# 限流
# ══════════════════════════════════════════════════════════════
def test_rate_limit_blocks_after_limit(client, monkeypatch):
    """超过每 IP 每分钟额度后返回 429 + Retry-After + 统一错误信封。"""
    monkeypatch.setattr(app_settings, "rate_limit_enabled", True)
    monkeypatch.setattr(app_settings, "rate_limit_per_minute", 3)
    monkeypatch.setattr(app_settings, "rate_limit_auth_per_minute", 100)

    for _ in range(3):
        r = client.get("/api/health")
        assert r.status_code == 200

    r = client.get("/api/health")
    assert r.status_code == 429, r.text
    assert r.headers.get("retry-after"), "429 必须带 Retry-After"
    body = r.json()["error"]
    assert body["code"] == "RATE_LIMITED"
    assert body["retryable"] is True
    assert body["trace_id"]


def test_auth_bucket_is_stricter_and_separate(client, monkeypatch):
    """登录/注册/找回密码用更严的桶，且不会把普通接口的额度吃光。"""
    monkeypatch.setattr(app_settings, "rate_limit_enabled", True)
    monkeypatch.setattr(app_settings, "rate_limit_per_minute", 100)
    monkeypatch.setattr(app_settings, "rate_limit_auth_per_minute", 2)

    for _ in range(2):
        r = client.post("/api/auth/login", json={"account": "nobody@campus.test", "password": "x"})
        assert r.status_code != 429, r.text

    blocked = client.post("/api/auth/login", json={"account": "nobody@campus.test", "password": "x"})
    assert blocked.status_code == 429

    # 普通接口是另一个桶，不受影响
    assert client.get("/api/health").status_code == 200


def test_rate_limit_uses_x_real_ip_only_when_trust_proxy_enabled(client, monkeypatch):
    """在可信反代后面按 X-Real-IP 分桶：一个人超限不影响另一个真实 IP。"""
    monkeypatch.setattr(app_settings, "rate_limit_enabled", True)
    monkeypatch.setattr(app_settings, "rate_limit_per_minute", 2)
    monkeypatch.setattr(app_settings, "rate_limit_auth_per_minute", 100)
    monkeypatch.setattr(app_settings, "trust_proxy_headers", True)

    for _ in range(2):
        assert client.get("/api/health", headers={"X-Real-IP": "203.0.113.10"}).status_code == 200
    assert client.get("/api/health", headers={"X-Real-IP": "203.0.113.10"}).status_code == 429
    assert client.get("/api/health", headers={"X-Real-IP": "203.0.113.11"}).status_code == 200

    # 关闭信任开关时忽略该头，回到按 TCP 对端计数
    limiter.reset()
    monkeypatch.setattr(app_settings, "trust_proxy_headers", False)
    for _ in range(2):
        assert client.get("/api/health", headers={"X-Real-IP": "203.0.113.10"}).status_code == 200
    assert client.get("/api/health", headers={"X-Real-IP": "203.0.113.11"}).status_code == 429


def test_rate_limit_disabled_in_test_env(client):
    """测试环境默认关闭限流（conftest 设了 RATE_LIMIT_ENABLED=0），
    否则全量测试会被自己的限流拦住。"""
    assert app_settings.rate_limit_enabled is False
    for _ in range(5):
        assert client.get("/api/health").status_code == 200


# ══════════════════════════════════════════════════════════════
# 请求日志 / 请求 ID
# ══════════════════════════════════════════════════════════════
def test_request_id_header_is_returned_and_echoed(client):
    r = client.get("/api/health")
    assert r.headers.get("x-request-id")

    r2 = client.get("/api/health", headers={"X-Request-Id": "trace-abc-123"})
    assert r2.headers.get("x-request-id") == "trace-abc-123"


def test_json_log_formatter_produces_one_line_json():
    fmt = JsonFormatter()
    record = logging.LogRecord(
        name="app.test", level=logging.INFO, pathname=__file__, lineno=1,
        msg="hello %s", args=("world",), exc_info=None,
    )
    line = fmt.format(record)
    assert "\n" not in line
    payload = json.loads(line)
    assert payload["level"] == "INFO"
    assert payload["logger"] == "app.test"
    assert payload["message"] == "hello world"
    assert "ts" in payload


# ══════════════════════════════════════════════════════════════
# 就绪探针
# ══════════════════════════════════════════════════════════════
def test_ready_returns_200_when_db_ok(client):
    r = client.get("/api/health/ready")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "ready"
    assert r.json()["db"] == "ok"


def test_ready_returns_503_when_db_unreachable(client, monkeypatch):
    import app.core.db as db_module

    def _boom(*_a, **_kw):
        raise RuntimeError("数据库连不上")

    monkeypatch.setattr(db_module, "SessionLocal", _boom)
    r = client.get("/api/health/ready")
    assert r.status_code == 503, r.text
    assert r.json()["status"] == "not_ready"


# ══════════════════════════════════════════════════════════════
# 数据库迁移
# ══════════════════════════════════════════════════════════════
def _test_engine():
    import os

    return create_engine(os.environ["DATABASE_URL"], future=True, pool_pre_ping=True)


@pytest.fixture
def clean_migrations():
    """每个迁移用例前清空 schema_migrations 记录。"""
    engine = _test_engine()
    try:
        with engine.begin() as conn:
            conn.execute(text("DROP TABLE IF EXISTS schema_migrations"))
        yield engine
    finally:
        with engine.begin() as conn:
            conn.execute(text("DROP TABLE IF EXISTS schema_migrations"))
        engine.dispose()


def test_migrate_up_is_idempotent(clean_migrations):
    from scripts.migrate import apply_up, migration_files, status

    engine = clean_migrations
    files = migration_files()
    assert files, "backend/migrations/ 下应该有迁移文件"

    first = apply_up(engine)
    applied = [r for r in first if r["status"] == "applied"]
    assert applied, f"首次 up 应应用迁移，实际 {first}"

    second = apply_up(engine)
    assert second == [], f"再跑一次 up 不应重复应用，实际 {second}"

    states = {r["version"]: r["state"] for r in status(engine)}
    assert all(v == "applied" for v in states.values()), states


def test_migrate_recreates_missing_table(clean_migrations):
    """迁移真的能补表：删掉一张表 + 清掉记录 → up 之后表回来了。"""
    from scripts.migrate import apply_up

    engine = clean_migrations
    apply_up(engine)

    with engine.begin() as conn:
        conn.execute(text("DROP TABLE IF EXISTS teacher_confirmations"))
        conn.execute(text("DELETE FROM schema_migrations WHERE version = '0001'"))

    result = apply_up(engine)
    assert any(r["status"] == "applied" and r["version"] == "0001" for r in result), result

    with engine.connect() as conn:
        found = conn.execute(
            text(
                "SELECT COUNT(*) FROM information_schema.tables "
                "WHERE table_schema = DATABASE() AND table_name = 'teacher_confirmations'"
            )
        ).scalar_one()
    assert found == 1, "迁移应该把表补回来"


def test_migrate_detects_checksum_mismatch(clean_migrations):
    """迁移文件被改过（校验和漂移）时 status 能报出来，而不是静默跳过。"""
    from scripts.migrate import apply_up, status

    engine = clean_migrations
    apply_up(engine)

    with engine.begin() as conn:
        conn.execute(
            text("UPDATE schema_migrations SET checksum = :c WHERE version = '0001'"),
            {"c": "0" * 64},
        )

    states = {r["version"]: r["state"] for r in status(engine)}
    assert states["0001"] == "checksum_mismatch"


# ══════════════════════════════════════════════════════════════
# 生产就绪检查
# ══════════════════════════════════════════════════════════════
def test_production_check_flags_dev_defaults():
    from app.core.config import Settings
    from scripts.check_production_ready import check_settings

    s = Settings(
        app_env="development",
        debug=True,
        secret_key="short",
        cors_origins="http://localhost:5173",
        campus_user_ids="",
        rate_limit_enabled=False,
        enable_private_network=True,
    )
    findings = check_settings(s)
    codes = {f.code for f in findings if f.level == "error"}
    assert {"APP_ENV", "SECRET_KEY", "DEBUG", "CORS_ORIGINS", "CAMPUS_USER_IDS", "RATE_LIMIT_ENABLED"} <= codes
    assert any(f.code == "ENABLE_PRIVATE_NETWORK" and f.level == "warn" for f in findings)


def test_production_check_passes_for_production_config():
    from app.core.config import Settings
    from scripts.check_production_ready import check_settings

    s = Settings(
        app_env="production",
        debug=False,
        secret_key="k" * 48,
        cors_origins="https://campus.example.edu",
        campus_user_ids="u_2025001,u_2025002",
        rate_limit_enabled=True,
        enable_private_network=False,
    )
    errors = [f for f in check_settings(s) if f.level == "error"]
    assert errors == [], errors


def test_seed_accounts_blocked_unless_allow_seed_accounts_enabled():
    """非本地环境默认拒绝种子账号；只有显式开启预览开关才放行。"""
    from app.core.config import Settings

    strict = Settings(
        app_env="production",
        allow_seed_accounts=False,
        campus_user_ids="u_student,u_teacher,u_admin,u_2025001",
    )
    assert strict.campus_access("u_student", "student@campus.test") is False
    assert strict.campus_access("u_teacher", "teacher@campus.test") is False
    assert strict.campus_access("u_2025001", "real@example.org") is True

    preview = Settings(
        app_env="production",
        allow_seed_accounts=True,
        campus_user_ids="",
    )
    assert preview.campus_access("u_student", "student@campus.test") is True
    assert preview.campus_access("u_admin", "admin@campus.test") is True
    assert preview.campus_access("u_other", "other@example.org") is False


def test_production_check_warns_when_seed_accounts_allowed():
    from app.core.config import Settings
    from scripts.check_production_ready import check_settings

    s = Settings(
        app_env="production",
        debug=False,
        secret_key="k" * 48,
        cors_origins="https://campus.example.edu",
        campus_user_ids="u_2025001",
        allow_seed_accounts=True,
        rate_limit_enabled=True,
        enable_private_network=False,
    )
    findings = check_settings(s)
    assert any(f.code == "ALLOW_SEED_ACCOUNTS" and f.level == "warn" for f in findings)


def test_production_check_flags_demo_accounts(db, seeded):
    """库里有演示账号（u_student / @campus.test）就不能上线。"""
    from scripts.check_production_ready import check_database

    findings = check_database(db)
    assert any(f.code == "DEMO_ACCOUNTS" and f.level == "error" for f in findings), findings


def test_production_check_clean_db_has_no_demo_account_finding(db):
    """没有演示账号时不报 DEMO_ACCOUNTS。"""
    from scripts.check_production_ready import check_database

    findings = check_database(db)
    assert not any(f.code == "DEMO_ACCOUNTS" for f in findings), findings
