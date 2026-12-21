"""仅使用临时评估文件；不改仓库评估集，不调用模型。"""

import json
import sys
from types import SimpleNamespace

import pytest

from scripts import build_search_eval_set as builder, run_search_eval as runner
from scripts.search_eval_schema import validate_items


def _item(key, query):
    return dict(id=key, category="exact_term", query=query, annotation_source="auto",
                expected_resource_ids=["r1"], expected_empty=False, note="测试样本")


@pytest.mark.parametrize("append", [False, True])
def test_rebuild_keeps_human_and_unique_queries(tmp_path, monkeypatch, append):
    path = tmp_path / "eval.json"
    human = dict(_item("q001", "人工样本"), annotation_source="human",
                 annotator="test-fixture", annotated_at="2026-12-20")
    original = [human, _item("q009", "旧样本")]
    path.write_text(json.dumps(original), encoding="utf-8")
    monkeypatch.setattr(builder, "OUT_PATH", path)
    monkeypatch.setattr(sys, "argv", ["build"] + (["--append"] if append else []))
    monkeypatch.setattr(builder, "build", lambda _: [
        _item("q001", "人工样本"), _item("q002", "新样本"),
        dict(_item("q003", "新样本"), expected_resource_ids=["r2"]),
    ])
    builder.main()
    merged = json.loads(path.read_text(encoding="utf-8"))
    assert merged[0] == human
    assert len(merged) == (3 if append else 2)
    if append:
        assert merged[1] == original[1]
    assert merged[-1]["expected_resource_ids"] == ["r1", "r2"]
    assert not validate_items(merged)


def test_invalid_annotation_never_overwritten(tmp_path, monkeypatch):
    path = tmp_path / "eval.json"
    raw = json.dumps([dict(_item("x", "资料"), annotation_source="human")])
    path.write_text(raw, encoding="utf-8")
    monkeypatch.setattr(builder, "OUT_PATH", path)
    monkeypatch.setattr(sys, "argv", ["build"])
    monkeypatch.setattr(builder, "build", lambda _: [_item("x", "资料")])
    with pytest.raises(SystemExit):
        builder.main()
    assert path.read_text(encoding="utf-8") == raw
    assert validate_items([dict(_item("x", "资料"), forbidden_resource_ids=["r1"])])


def test_search_metric_denominators(monkeypatch):
    assert runner._precision_at_k(["r1"], ["r1"], 5) == 0.2
    monkeypatch.setattr(runner, "load_user_context", lambda *_: None)
    monkeypatch.setattr(runner, "hybrid_search", lambda *a, **kw: [
        SimpleNamespace(resource_id="r1"), SimpleNamespace(resource_id="r2")
    ])
    db = SimpleNamespace(get=lambda model, rid: SimpleNamespace(
        id=rid, title="测试", status="published", visibility="campus"
    ))
    assert runner.permission_check(db, [])["rate"] is None
    items = [{"query": "同名查询", "category": "permission_mix",
              "forbidden_resource_ids": ids} for ids in (["r1", "r2"], [])]
    assert runner.permission_check(db, items)["rate"] == 0.5
