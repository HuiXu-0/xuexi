"""生产就绪检查（M18 生产保障）。

上线前跑一遍，把「配置还是开发默认值」「演示账号还在库里」这类问题挡在门口：

    python scripts/check_production_ready.py
    python scripts/check_production_ready.py --database-url "mysql+pymysql://..."

退出码 0 = 没有阻塞项；1 = 有阻塞项（`error` 级）。

检查项：
- 应用配置：APP_ENV 非本地、SECRET_KEY 不是默认值且够长、DEBUG 关闭、
  CORS 白名单没有 localhost/127.0.0.1、受控开通名单非空、限流开着
- 数据库：不存在演示账号（u_student / u_teacher / u_admin / @campus.test）
- 数据库：表结构与迁移状态（有 pending 迁移会提示）

说明：这些检查**不能替代**预发布环境的真实验收（HTTPS、跨设备读写、
备份恢复演练），只用来挡「明显还没准备好就上线」的低级错误。
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

DEMO_USER_IDS = ("u_student", "u_teacher", "u_admin")
DEMO_EMAIL_SUFFIX = "@campus.test"


@dataclass
class Finding:
    level: str  # "error" | "warn"
    code: str
    message: str


def check_settings(settings) -> list[Finding]:
    """纯函数：只看配置对象，不碰数据库。"""
    findings: list[Finding] = []

    if settings.local_mode:
        findings.append(
            Finding(
                "error",
                "APP_ENV",
                f"APP_ENV={settings.app_env} 是本地模式；生产必须设为 production",
            )
        )
    if settings.secret_key == "dev-only-change-me" or len(settings.secret_key) < 32:
        findings.append(
            Finding(
                "error",
                "SECRET_KEY",
                "SECRET_KEY 仍是默认值或长度不足 32；"
                "生成方式：python -c \"import secrets;print(secrets.token_urlsafe(48))\"",
            )
        )
    if settings.debug:
        findings.append(
            Finding("error", "DEBUG", "DEBUG 仍为 true；生产应设 DEBUG=false")
        )
    bad_origins = [
        o
        for o in settings.cors_origin_list
        if "localhost" in o or "127.0.0.1" in o
    ]
    if bad_origins:
        findings.append(
            Finding(
                "error",
                "CORS_ORIGINS",
                f"CORS 白名单还包含本机地址：{', '.join(bad_origins)}；生产应只保留正式站点域名",
            )
        )
    if settings.enable_private_network:
        findings.append(
            Finding(
                "warn",
                "ENABLE_PRIVATE_NETWORK",
                "ENABLE_PRIVATE_NETWORK 开着：白名单里的公网源可以访问本机回环地址；"
                "独立部署的后端不在本机时应设 false",
            )
        )
    if not settings.campus_user_ids.strip():
        findings.append(
            Finding(
                "error",
                "CAMPUS_USER_IDS",
                "CAMPUS_USER_IDS 为空：受控开通名单未配置，核验后的账号会进不来",
            )
        )
    if getattr(settings, "allow_seed_accounts", False):
        findings.append(
            Finding(
                "warn",
                "ALLOW_SEED_ACCOUNTS",
                "ALLOW_SEED_ACCOUNTS 开启：种子账号可在非本地环境登录；"
                "仅限预览/演示部署，真实试点前必须关闭并配置受控名单",
            )
        )
    if getattr(settings, "allow_self_registration", False):
        findings.append(
            Finding(
                "warn",
                "ALLOW_SELF_REGISTRATION",
                "ALLOW_SELF_REGISTRATION 开启：非本地环境开放邮箱自助注册（一律学生账号）；"
                "仅限预览/演示部署，真实试点前必须关闭并配置受控名单",
            )
        )
        if not getattr(settings, "email_delivery_configured", False):
            findings.append(
                Finding(
                    "error",
                    "SMTP",
                    "开放邮箱注册但 SMTP 未配置完整：注册验证码无法发送",
                )
            )
        if not getattr(settings, "turnstile_enabled", False):
            findings.append(
                Finding(
                    "warn",
                    "TURNSTILE",
                    "开放邮箱注册但未配置 Turnstile 人机验证：发送验证码接口仅靠频率限制防刷",
                )
            )
    if not settings.rate_limit_enabled:
        findings.append(
            Finding("error", "RATE_LIMIT_ENABLED", "限流被关闭；生产必须开启")
        )
    return findings


def check_database(db) -> list[Finding]:
    """纯函数：检查数据库里的演示数据。"""
    from sqlalchemy import text

    findings: list[Finding] = []

    demo_users = db.execute(
        text(
            "SELECT id, email FROM users "
            "WHERE id IN :ids OR email LIKE :suffix"
        ),
        {"ids": DEMO_USER_IDS, "suffix": f"%{DEMO_EMAIL_SUFFIX}"},
    ).all()
    if demo_users:
        ids = ", ".join(r[0] for r in demo_users[:10])
        findings.append(
            Finding(
                "error",
                "DEMO_ACCOUNTS",
                f"库里还有 {len(demo_users)} 个演示/测试账号（{ids}…）；"
                "测试库账号与样例数据不得复制到生产",
            )
        )

    # 迁移状态（schema_migrations 表可能还没建）
    try:
        rows = db.execute(
            text("SELECT version FROM schema_migrations ORDER BY version")
        ).all()
        applied = {r[0] for r in rows}
        from scripts.migrate import migration_files

        pending = [f["version"] for f in migration_files() if f["version"] not in applied]
        if pending:
            findings.append(
                Finding(
                    "warn",
                    "MIGRATIONS",
                    f"有 {len(pending)} 条迁移未应用（{', '.join(pending)}）；"
                    "上线前执行 python scripts/migrate.py up",
                )
            )
    except Exception:  # noqa: BLE001
        findings.append(
            Finding(
                "warn",
                "MIGRATIONS",
                "schema_migrations 表不存在（还没接入迁移机制）；"
                "先执行 python scripts/migrate.py baseline",
            )
        )

    return findings


def run_checks(settings, db) -> list[Finding]:
    return check_settings(settings) + check_database(db)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="生产就绪检查")
    parser.add_argument("--database-url", default=None, help="覆盖 DATABASE_URL")
    args = parser.parse_args(argv)

    # 不用 get_settings()：它在非本地 + 默认密钥时直接抛异常，
    # 那样就看不到「具体哪几项没过」了。
    from app.core.config import Settings
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    settings = Settings()
    if args.database_url:
        settings.database_url = args.database_url

    findings = check_settings(settings)
    try:
        engine = create_engine(settings.database_url, future=True, pool_pre_ping=True)
        try:
            with Session(engine) as db:
                findings += check_database(db)
        finally:
            engine.dispose()
    except Exception as exc:  # noqa: BLE001
        findings.append(Finding("error", "DATABASE", f"数据库连不上：{str(exc)[:200]}"))

    errors = [f for f in findings if f.level == "error"]
    warns = [f for f in findings if f.level == "warn"]

    print(f"生产就绪检查 · APP_ENV={settings.app_env}")
    if not findings:
        print("  ✅ 全部通过，没有阻塞项")
    for f in findings:
        mark = "✗" if f.level == "error" else "!"
        print(f"  {mark} [{f.code}] {f.message}")
    print(f"\n  结果：{len(errors)} 项阻塞 / {len(warns)} 项提示")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
