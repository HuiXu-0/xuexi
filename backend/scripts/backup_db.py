"""数据库备份（M18 生产保障）。

用法（在 backend/ 目录下）：

    python scripts/backup_db.py                      # 备份 DATABASE_URL 指向的库
    python scripts/backup_db.py --out-dir D:/backups --keep 7
    python scripts/backup_db.py --database campus_platform

行为：
- 用 `mysqldump --single-transaction` 做一致性快照（InnoDB 不锁表）
- 输出 gzip 压缩的 SQL：`<out-dir>/<库名>_YYYYmmdd_HHMMSS.sql.gz`
- 保留最近 `--keep` 份（默认 14），更早的自动清理
- 口令走环境变量 `MYSQL_PWD` 传给 mysqldump，不出现在命令行参数里
- 打印文件路径、大小、耗时、备份里的建表语句数（用来确认不是空文件）

恢复见 `restore_db.py`（默认恢复到新库，**不会**直接覆盖现有库）。
"""

from __future__ import annotations

import argparse
import gzip
import os
import re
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

DEFAULT_OUT_DIR = BACKEND_ROOT / "backups"


def _resolve_mysqldump(explicit: str | None) -> str:
    candidate = explicit or os.environ.get("MYSQLDUMP_PATH") or "mysqldump"
    if Path(candidate).exists():
        return candidate
    found = shutil.which(candidate)
    if found:
        return found
    raise SystemExit(
        f"找不到 mysqldump（尝试了 {candidate!r}）。"
        "请设置环境变量 MYSQLDUMP_PATH 指向 mysqldump 可执行文件。"
    )


def backup(
    database_url: str,
    *,
    out_dir: Path = DEFAULT_OUT_DIR,
    keep: int = 14,
    mysqldump: str | None = None,
    database: str | None = None,
) -> dict:
    """做一次备份，返回结果摘要。"""
    url = make_url(database_url)
    db_name = database or url.database
    if not db_name:
        raise SystemExit("DATABASE_URL 里没有库名")

    exe = _resolve_mysqldump(mysqldump)
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    target = out_dir / f"{db_name}_{stamp}.sql.gz"

    cmd = [
        exe,
        "-h", url.host or "127.0.0.1",
        "-P", str(url.port or 3306),
        "-u", url.username or "root",
        "--single-transaction",
        "--quick",
        "--routines",
        "--triggers",
        "--events",
        "--no-tablespaces",
        "--default-character-set=utf8mb4",
        "--set-gtid-purged=OFF",
        db_name,
    ]
    env = {**os.environ, "MYSQL_PWD": url.password or ""}

    started = time.perf_counter()
    proc = subprocess.run(cmd, capture_output=True, env=env)
    duration_ms = int((time.perf_counter() - started) * 1000)

    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        # 排除口令警告，剩下的才是真错误
        err_lines = [l for l in err.splitlines() if "Using a password" not in l]
        raise SystemExit(f"mysqldump 失败（{proc.returncode}）：{' '.join(err_lines)[:400]}")

    sql_bytes = proc.stdout
    if not sql_bytes.strip():
        raise SystemExit("mysqldump 输出为空，备份无效")

    with gzip.open(target, "wb") as fh:
        fh.write(sql_bytes)

    # 建表语句数：确认备份里真的有表结构
    tables = len(re.findall(rb"CREATE TABLE", sql_bytes))

    # 保留最近 keep 份
    removed: list[str] = []
    if keep > 0:
        existing = sorted(out_dir.glob(f"{db_name}_*.sql.gz"), key=lambda p: p.stat().st_mtime)
        for old in existing[:-keep] if len(existing) > keep else []:
            old.unlink(missing_ok=True)
            removed.append(old.name)

    return {
        "file": str(target),
        "bytes": target.stat().st_size,
        "raw_bytes": len(sql_bytes),
        "duration_ms": duration_ms,
        "tables": tables,
        "database": db_name,
        "removed_old": removed,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="数据库备份（mysqldump + gzip）")
    parser.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR))
    parser.add_argument("--keep", type=int, default=14, help="保留最近几份（默认 14，0 = 不清理）")
    parser.add_argument("--database", default=None, help="库名（默认取 DATABASE_URL 里的库）")
    parser.add_argument("--database-url", default=None, help="覆盖 DATABASE_URL")
    parser.add_argument("--mysqldump", default=None, help="mysqldump 路径（默认 MYSQLDUMP_PATH 或 PATH）")
    args = parser.parse_args(argv)

    from app.core.config import get_settings

    url = args.database_url or get_settings().database_url
    result = backup(
        url,
        out_dir=Path(args.out_dir),
        keep=args.keep,
        mysqldump=args.mysqldump,
        database=args.database,
    )
    print(f"  ✅ 备份完成：{result['file']}")
    print(
        f"     库 {result['database']} · {result['bytes'] / 1024:.1f} KB（原始 {result['raw_bytes'] / 1024:.1f} KB）"
        f" · {result['tables']} 张表 · 耗时 {result['duration_ms']} ms"
    )
    if result["removed_old"]:
        print(f"     清理旧备份：{', '.join(result['removed_old'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
