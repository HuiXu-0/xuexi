"""数据库恢复（M18 生产保障）。

用法（在 backend/ 目录下）：

    python scripts/restore_db.py backups/campus_platform_20261225_110000.sql.gz
    python scripts/restore_db.py <备份文件> --target-db campus_platform_drill

**安全约定（对应设计书「禁止直接用旧库覆盖新写入」）**：

- 默认恢复到**新库** `<源库>_restore_<时间戳>` —— 恢复用于核对/演练，
  不会碰正在服务的库；
- 目标库已存在且非空时**拒绝执行**，除非显式加 `--force`（生产回滚时由
  负责人确认后使用）；
- 打印恢复耗时与关键表行数，方便和备份时的数字比对。

恢复演练流程（本地/预发布）：

    python scripts/backup_db.py --out-dir backups
    python scripts/restore_db.py backups/campus_platform_xxx.sql.gz --target-db campus_platform_drill
    # 比对行数一致后，手动删掉演练库：DROP DATABASE campus_platform_drill
"""

from __future__ import annotations

import argparse
import gzip
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from sqlalchemy.engine import make_url  # noqa: E402

KEY_TABLES = (
    "users",
    "resources",
    "forum_groups",
    "forum_posts",
    "notifications",
    "audit_events",
)


def _resolve_mysql(explicit: str | None) -> str:
    candidate = explicit or os.environ.get("MYSQL_PATH") or "mysql"
    if Path(candidate).exists():
        return candidate
    found = shutil.which(candidate)
    if found:
        return found
    raise SystemExit(
        f"找不到 mysql 客户端（尝试了 {candidate!r}）。"
        "请设置环境变量 MYSQL_PATH 指向 mysql 可执行文件。"
    )


def _connect(url, database: str | None = None):
    import pymysql

    return pymysql.connect(
        host=url.host or "127.0.0.1",
        port=url.port or 3306,
        user=url.username or "root",
        password=url.password or "",
        database=database,
        charset="utf8mb4",
        connect_timeout=10,
        autocommit=True,
    )


def _table_counts(url, database: str) -> dict[str, int]:
    # 必须连到目标库（不选库时 `SELECT COUNT(*) FROM t` 会报 No database selected）
    conn = _connect(url, database=database)
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema=%s",
            (database,),
        )
        tables = {r[0] for r in cur.fetchall()}
        out: dict[str, int] = {}
        for t in KEY_TABLES:
            if t in tables:
                cur.execute(f"SELECT COUNT(*) FROM `{database}`.`{t}`")
                out[t] = int(cur.fetchone()[0])
        return out
    finally:
        conn.close()


def restore(
    backup_file: Path,
    database_url: str,
    *,
    target_db: str | None = None,
    force: bool = False,
    mysql: str | None = None,
) -> dict:
    if not backup_file.exists():
        raise SystemExit(f"备份文件不存在：{backup_file}")

    url = make_url(database_url)
    source_db = url.database or "campus_platform"
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    target = target_db or f"{source_db}_restore_{stamp}"
    exe = _resolve_mysql(mysql)

    # ── 目标库安全检查 ──
    conn = _connect(url)
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema=%s",
            (target,),
        )
        existing_tables = int(cur.fetchone()[0])
        if existing_tables > 0 and not force:
            raise SystemExit(
                f"目标库 `{target}` 已存在且有 {existing_tables} 张表。\n"
                "  拒绝覆盖已有库（避免用旧备份盖掉新写入）。\n"
                f"  换个空库名：--target-db {source_db}_restore_{stamp}\n"
                "  确认要覆盖请加 --force（生产回滚须负责人确认）。"
            )
        cur.execute(f"CREATE DATABASE IF NOT EXISTS `{target}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci")
    finally:
        conn.close()

    env = {**os.environ, "MYSQL_PWD": url.password or ""}
    cmd = [
        exe,
        "-h", url.host or "127.0.0.1",
        "-P", str(url.port or 3306),
        "-u", url.username or "root",
        "--default-character-set=utf8mb4",
        target,
    ]

    started = time.perf_counter()
    opener = gzip.open if backup_file.suffix == ".gz" else open
    # 不能用 subprocess.run(stdin=fh)：gzip.open 返回的对象没有独立文件描述符
    # （subprocess 会退回读底层 fd，拿到的是未解压的压缩字节 → mysql 报 ASCII '\0'）。
    # 这里流式写进 mysql 的 stdin，大备份也不会整份读进内存。
    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
    )
    assert proc.stdin is not None
    try:
        with opener(backup_file, "rb") as fh:
            shutil.copyfileobj(fh, proc.stdin, length=1024 * 1024)
        proc.stdin.close()
    except BrokenPipeError:
        # mysql 提前退出（报错），下面的 stderr 会给出原因
        pass
    stderr_bytes = proc.stderr.read() if proc.stderr else b""
    proc.wait()
    duration_ms = int((time.perf_counter() - started) * 1000)

    if proc.returncode != 0:
        err = stderr_bytes.decode("utf-8", errors="replace").strip()
        err_lines = [l for l in err.splitlines() if "Using a password" not in l]
        raise SystemExit(f"mysql 恢复失败（{proc.returncode}）：{' '.join(err_lines)[:400]}")

    counts = _table_counts(url, target)
    return {
        "target_db": target,
        "duration_ms": duration_ms,
        "bytes": backup_file.stat().st_size,
        "counts": counts,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="数据库恢复（默认恢复到新库）")
    parser.add_argument("backup", help="备份文件（.sql 或 .sql.gz）")
    parser.add_argument("--target-db", default=None, help="目标库名（默认 <源库>_restore_<时间戳>）")
    parser.add_argument("--force", action="store_true", help="目标库非空时也覆盖（危险）")
    parser.add_argument("--database-url", default=None, help="覆盖 DATABASE_URL（取连接信息）")
    parser.add_argument("--mysql", default=None, help="mysql 客户端路径（默认 MYSQL_PATH 或 PATH）")
    args = parser.parse_args(argv)

    from app.core.config import get_settings

    url = args.database_url or get_settings().database_url
    result = restore(
        Path(args.backup),
        url,
        target_db=args.target_db,
        force=args.force,
        mysql=args.mysql,
    )
    print(f"  ✅ 已恢复到 `{result['target_db']}`")
    print(f"     耗时 {result['duration_ms']} ms · 备份 {result['bytes'] / 1024:.1f} KB")
    if result["counts"]:
        print("     关键表行数：" + " · ".join(f"{k}={v}" for k, v in result["counts"].items()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
