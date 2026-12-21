"""搜索评估集的共享结构校验。"""

from __future__ import annotations

from datetime import date
from typing import Any

VALID_SOURCES = {"auto", "human"}
VALID_CATEGORIES = {
    "exact_term",
    "synonym",
    "cross_type",
    "natural_goal",
    "competition_time",
    "no_result",
    "permission_mix",
}


def validate_items(items: Any) -> list[str]:
    """返回所有结构问题；人工样本必须能追溯标注人和日期。"""
    problems: list[str] = []
    if not isinstance(items, list) or not items:
        return ["评估集必须是非空数组。"]

    seen_ids: set[str] = set()
    for index, item in enumerate(items, start=1):
        prefix = f"第 {index} 条"
        if not isinstance(item, dict):
            problems.append(f"{prefix}不是对象。")
            continue

        item_id = item.get("id")
        if not isinstance(item_id, str) or not item_id.strip():
            problems.append(f"{prefix}缺少非空 id。")
        elif item_id in seen_ids:
            problems.append(f"{prefix}的 id {item_id!r} 重复。")
        else:
            seen_ids.add(item_id)

        if not isinstance(item.get("query"), str) or not item["query"].strip():
            problems.append(f"{prefix}缺少非空 query。")
        category = item.get("category")
        if not isinstance(category, str) or category not in VALID_CATEGORIES:
            problems.append(f"{prefix}的 category 不在七类受控词表内。")

        source = item.get("annotation_source")
        if not isinstance(source, str) or source not in VALID_SOURCES:
            problems.append(f"{prefix}的 annotation_source 必须是 auto 或 human。")

        expected = item.get("expected_resource_ids")
        if not isinstance(expected, list) or any(
            not isinstance(resource_id, str) or not resource_id.strip()
            for resource_id in expected
        ):
            problems.append(f"{prefix}的 expected_resource_ids 必须是非空字符串数组（可为空数组）。")
        elif len(expected) != len(set(expected)):
            problems.append(f"{prefix}的期望资源 ID 有重复项。")
        else:
            forbidden = item.get("forbidden_resource_ids", [])
            if not isinstance(forbidden, list) or any(
                not isinstance(rid, str) or not rid.strip() for rid in forbidden
            ):
                problems.append(f"{prefix}的禁止资源 ID 必须是字符串数组。")
            elif set(expected).intersection(forbidden):
                problems.append(f"{prefix}不能同时要求返回和禁止返回同一资源。")

        expected_empty = item.get("expected_empty")
        if not isinstance(expected_empty, bool):
            problems.append(f"{prefix}的 expected_empty 必须是布尔值。")
        elif expected_empty and isinstance(expected, list) and expected:
            problems.append(f"{prefix}标记为期望空结果，但仍列出了期望资源。")
        elif (
            not expected_empty
            and isinstance(expected, list)
            and not expected
        ):
            problems.append(f"{prefix}期望非空结果，但没有列出任何期望资源。")

        if not isinstance(item.get("note"), str) or not item["note"].strip():
            problems.append(f"{prefix}缺少判断依据 note。")

        if source == "human":
            annotator = item.get("annotator")
            if not isinstance(annotator, str) or not annotator.strip():
                problems.append(f"{prefix}标为 human，但没有 annotator。")
            annotated_at = item.get("annotated_at")
            try:
                parsed_date = date.fromisoformat(annotated_at)
                if parsed_date.isoformat() != annotated_at:
                    raise ValueError("日期格式不是 YYYY-MM-DD")
            except (TypeError, ValueError):
                problems.append(f"{prefix}标为 human，但 annotated_at 不是 YYYY-MM-DD 日期。")

    return problems
