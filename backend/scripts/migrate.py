"""数据库迁移（M18 生产保障）。

用法（在 backend/ 目录下）：

    python scripts/migrate.py status      # 看哪些迁移已应用、哪些待应用
    python scripts/migrate.py up          # 应用全部待应用的迁移
    python scripts/migrate.py baseline    # 把现有迁移文件登记为「已应用」（已有库首次接入时用）

约定：
- 迁移文件放在 `backend/migrations/`，命名 `NNNN_说明.sql`（按文件名排序执行）
- 每条语句以行尾分号结尾；只写普通 DDL/DML，不要写存储过程
- 已应用的迁移记录在 `schema_migrations` 表，含文件 sha256 校验和 ——
  文件被改过会报「校验和不一致」，防止「改了迁移却没重跑」的静默漂移
- 每条迁移记录实际耗时（演练迁移时用来报告）

与 `schema.sql` 的关系：
- 新库：先导 `schema.sql`（含全部表），再 `baseline`（或直接 `up`，迁移都是 IF NOT EXISTS）
- 旧库升级：`migrate.py up` 按序补上新增的表/列
- 应用启动时的 `ensure_columns` 仍保留，作为「漏跑迁移」的最后一道兜底
"""

from __future__ import annotations

import argparse
import hashlib
import re
import sys
import time
from datetime import datetime
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.engine import Engine  # noqa: E402

MIGRATIONS_DIR = BACKEND_ROOT / "migrations"

_SCHEMA_MIGRATIONS_DDL = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version     VARCHAR(64)  NOT NULL,
    name        VARCHAR(255) NOT NULL,
    checksum    CHAR(64)     NOT NULL,
    applied_at  DATETIME     NOT NULL,
    duration_ms INT          NOT NULL DEFAULT 0,
    PRIMARY KEY (version)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
"""


def _engine(database_url: str | None = None) -> Engine:
    from app.core.config import get_settings

    url = database_url or get_settings().database_url
    return create_engine(url, future=True, pool_pre_ping=True)


def migration_files() -> list[dict]:
    """列出迁移文件（按版本号排序）。"""
    if not MIGRATIONS_DIR.exists():
        return []
    out: list[dict] = []
    for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
        m = re.match(r"^(\d+)_(.+)\.sql$", path.name)
        if not m:
            continue
        out.append(
            {
                "version": m.group(1),
                "name": m.group(2),
                "path": path,
                "checksum": hashlib.sha256(path.read_bytes()).hexdigest(),
            }
        )
    return out


def split_statements(sql_text: str) -> list[str]:
    """把迁移文件切成单条语句。

    去掉 `--` 注释行，按「行尾分号」切分 —— 迁移文件里不要写存储过程
    或字符串里带换行的语句（本项目的迁移都是普通 DDL）。
    """
    cleaned: list[str] = []
    for line in sql_text.splitlines():
        if line.strip().startswith("--"):
            continue
        cleaned.append(line)

    statements: list[str] = []
    buf: list[str] = []
    for line in cleaned:
        buf.append(line)
        if line.rstrip().endswith(";"):
            stmt = "\n".join(buf).strip().rstrip(";").strip()
            if stmt:
                statements.append(stmt)
            buf = []
    rest = "\n".join(buf).strip()
    if rest:
        statements.append(rest)
    return statements


def _ensure_table(engine: Engine) -> None:
    with engine.begin() as conn:
        conn.execute(text(_SCHEMA_MIGRATIONS_DDL))


def _applied(engine: Engine) -> dict[str, dict]:
    _ensure_table(engine)
    with engine.connect() as conn:
        rows = conn.execute(
            text("SELECT version, name, checksum, applied_at, duration_ms FROM schema_migrations")
        ).all()
    return {
        r[0]: {
            "name": r[1],
            "checksum": r[2],
            "applied_at": r[3],
            "duration_ms": r[4],
        }
        for r in rows
    }


def status(engine: Engine) -> list[dict]:
    """每个迁移文件的状态：applied / pending / checksum_mismatch。"""
    applied = _applied(engine)
    out: list[dict] = []
    for f in migration_files():
        rec = applied.get(f["version"])
        if rec is None:
            state = "pending"
        elif rec["checksum"] != f["checksum"]:
            state = "checksum_mismatch"
        else:
            state = "applied"
        out.append(
            {
                "version": f["version"],
                "name": f["name"],
                "state": state,
                "applied_at": rec["applied_at"] if rec else None,
                "duration_ms": rec["duration_ms"] if rec else None,
            }
        )
    return out


def apply_up(engine: Engine) -> list[dict]:
    """按顺序应用待应用的迁移。某条失败即停（后面的不跑）。"""
    applied = _applied(engine)
    results: list[dict] = []
    for f in migration_files():
        rec = applied.get(f["version"])
        if rec is not None:
            if rec["checksum"] != f["checksum"]:
                results.append(
                    {
                        "version": f["version"],
                        "name": f["name"],
                        "status": "checksum_mismatch",
                    }
                )
            continue

        statements = split_statements(f["path"].read_text(encoding="utf-8"))
        started = time.perf_counter()
        try:
            with engine.begin() as conn:
                for stmt in statements:
                    conn.execute(text(stmt))
        except Exception as exc:  # noqa: BLE001
            results.append(
                {
                    "version": f["version"],
                    "name": f["name"],
                    "status": "failed",
                    "error": str(exc)[:400],
                }
            )
            break

        duration_ms = int((time.perf_counter() - started) * 1000)
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO schema_migrations (version, name, checksum, applied_at, duration_ms) "
                    "VALUES (:v, :n, :c, :t, :d)"
                ),
                {
                    "v": f["version"],
                    "n": f["name"],
                    "c": f["checksum"],
                    "t": datetime.now(),
                    "d": duration_ms,
                },
            )
        results.append(
            {
                "version": f["version"],
                "name": f["name"],
                "status": "applied",
                "duration_ms": duration_ms,
                "statements": len(statements),
            }
        )
    return results


def baseline(engine: Engine) -> list[dict]:
    """把现有迁移文件登记为「已应用」，不执行 SQL。

    用于：已有库（schema.sql 已导过 / 表早已存在）首次接入迁移机制时。
    """
    applied = _applied(engine)
    results: list[dict] = []
    for f in migration_files():
        rec = applied.get(f["version"])
        if rec is not None:
            results.append(
                {
                    "version": f["version"],
                    "name": f["name"],
                    "status": "already" if rec["checksum"] == f["checksum"] else "checksum_mismatch",
                }
            )
            continue
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO schema_migrations (version, name, checksum, applied_at, duration_ms) "
                    "VALUES (:v, :n, :c, :t, 0)"
                ),
                {
                    "v": f["version"],
                    "n": f["name"],
                    "c": f["checksum"],
                    "t": datetime.now(),
                },
            )
        results.append({"version": f["version"], "name": f["name"], "status": "baselined"})
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="数据库迁移（schema_migrations）")
    parser.add_argument("command", choices=("status", "up", "baseline"))
    parser.add_argument("--database-url", default=None, help="覆盖 DATABASE_URL")
    args = parser.parse_args(argv)

    engine = _engine(args.database_url)
    try:
        if args.command == "status":
            rows = status(engine)
            if not rows:
                print("  （backend/migrations/ 下没有迁移文件）")
            for r in rows:
                mark = {"applied": "✓", "pending": "·", "checksum_mismatch": "!"}[r["state"]]
                extra = ""
                if r["state"] == "applied":
                    extra = f"  {r['applied_at']}  {r['duration_ms']}ms"
                elif r["state"] == "checksum_mismatch":
                    extra = "  ⚠️ 文件已改过，与已应用记录不一致"
                print(f"  {mark} {r['version']}_{r['name']}  [{r['state']}]{extra}")
            return 0

        if args.command == "up":
            results = apply_up(engine)
            if not results:
                print("  ✅ 没有待应用的迁移（全部已应用）")
                return 0
            failed = False
            for r in results:
                if r["status"] == "applied":
                    print(
                        f"  ✅ {r['version']}_{r['name']} 已应用"
                        f"（{r['statements']} 条语句，{r['duration_ms']}ms）"
                    )
                elif r["status"] == "checksum_mismatch":
                    failed = True
                    print(f"  ⚠️ {r['version']}_{r['name']} 文件与已应用记录校验和不一致（未重跑）")
                elif r["status"] == "failed":
                    failed = True
                    print(f"  ✗ {r['version']}_{r['name']} 失败：{r['error']}")
            return 1 if failed else 0

        # baseline
        for r in baseline(engine):
            if r["status"] == "baselined":
                print(f"  ✓ {r['version']}_{r['name']} 已登记为已应用（未执行 SQL）")
            elif r["status"] == "already":
                print(f"  · {r['version']}_{r['name']} 早已登记")
            else:
                print(f"  ⚠️ {r['version']}_{r['name']} 校验和不一致")
        return 0
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
