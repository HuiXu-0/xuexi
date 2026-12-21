"""校验搜索评估集结构和标注来源声明。"""

from __future__ import annotations

import json
from pathlib import Path

from search_eval_schema import validate_items

EVAL_PATH = Path(__file__).resolve().parent.parent / "eval" / "search_eval_set.json"


def main() -> int:
    try:
        items = json.loads(EVAL_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"无法读取评估集：{exc}")
        return 1

    problems = validate_items(items)
    if problems:
        print("搜索评估集校验失败：")
        for problem in problems:
            print(f"  - {problem}")
        return 1

    sources = {}
    for item in items:
        source = item["annotation_source"]
        sources[source] = sources.get(source, 0) + 1
    print(
        "评估集结构有效："
        f"{len(items)} 条（人工标注 {sources.get('human', 0)} / "
        f"自动标注 {sources.get('auto', 0)}）"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
