"""日志配置。

日志里要带 trace_id，方便把前端请求、后端处理与审计记录串起来
（设计书 §10.1）。

M18 生产保障：`LOG_FORMAT=json` 时输出单行 JSON（便于采集/检索），
默认 `text` 便于本地阅读。两种格式都带时间、级别、logger 名。
"""

from __future__ import annotations

import json
import logging
import sys
from datetime import datetime


class JsonFormatter(logging.Formatter):
    """单行 JSON 日志。每条一行，方便按行采集。"""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "ts": datetime.fromtimestamp(record.created).astimezone().isoformat(
                timespec="milliseconds"
            ),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


def setup_logging(level: str = "INFO", fmt: str = "text") -> None:
    handler = logging.StreamHandler(sys.stdout)
    if fmt == "json":
        handler.setFormatter(JsonFormatter())
    else:
        handler.setFormatter(
            logging.Formatter(
                "%(asctime)s %(levelname)-7s [%(name)s] %(message)s",
                datefmt="%H:%M:%S",
            )
        )
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level)

    # 这些库太吵，压到 WARNING
    for noisy in ("uvicorn.access", "sqlalchemy.engine", "pymysql"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
