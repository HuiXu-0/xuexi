"""搜索评估跑分（项目书 §4.9 / §4.10）。

## 指标

| 指标 | 含义 |
|---|---|
| Recall@5 / Recall@10 | 期望结果有多少被检索出来 |
| Precision@5 | 前 5 条里有多少是期望的 |
| NDCG@10 | 位置加权（排得靠前也算对） |
| MRR | 第一个正确结果的倒数排名均值 |
| Empty Result Accuracy | 「本来就没有」的查询是否真的返回空 |
| **Permission Violation Rate** | ⚠️ 低权限用户看到了不该看到的内容的比例 |
| p50 / p95 延迟 | 检索耗时分布 |
| 每次查询成本 | 平均 token（仅 llm 模式有） |

## ⚠️ 关于「准确率」这两个字

`--by-source` 会把 `auto`（自动标注）与 `human`（人工标注）的分数**分开报**。

自动标注的期望结果是从种子数据推导的（「标题含 X 的资源」），
它只能验证「该在的有没有排出来」，**验证不了「对真实用户来说是不是好结果」**。

所以在人工标注补齐之前，报告里的数字只能叫「**自动标注基线**」，
不能叫「准确率」。

## 用法

```
python scripts/run_search_eval.py                    # 全量跑
python scripts/run_search_eval.py --by-source        # 按标注来源分开报
python scripts/run_search_eval.py --category exact_term
python scripts/run_search_eval.py --json report.json
```
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from app.core.db import SessionLocal  # noqa: E402
from app.models.agent_ops import AgentRun  # noqa: E402
from app.models.resources import Resource  # noqa: E402
from app.models.users import User  # noqa: E402
from app.services.permission_service import load_user_context  # noqa: E402
from app.services.resource_search_service import hybrid_search  # noqa: E402
from scripts.search_eval_schema import validate_items  # noqa: E402

EVAL_PATH = Path(__file__).resolve().parent.parent / "eval" / "search_eval_set.json"


# ══════════════════════════════════════════════════════════════
# 单条查询的指标
# ══════════════════════════════════════════════════════════════
def _recall_at_k(returned: list[str], expected: list[str], k: int) -> float:
    if not expected:
        return 1.0 if not returned else 0.0
    hit = len(set(returned[:k]) & set(expected))
    return hit / len(set(expected))


def _precision_at_k(returned: list[str], expected: list[str], k: int) -> float:
    top = returned[:k]
    if not top:
        return 0.0
    return len(set(top) & set(expected)) / k


def _dcg(returned: list[str], expected: list[str], k: int) -> float:
    if not expected:
        return 0.0
    gain = 0.0
    for i, rid in enumerate(returned[:k]):
        if rid in expected:
            gain += 1 / math.log2(i + 2)
    return gain


def _ndcg(returned: list[str], expected: list[str], k: int) -> float:
    if not expected:
        return 1.0 if not returned else 0.0
    ideal = _dcg(expected[:k], expected, k)
    if ideal <= 0:
        return 0.0
    return _dcg(returned, expected, k) / ideal


def _mrr(returned: list[str], expected: list[str]) -> float:
    if not expected:
        return 1.0 if not returned else 0.0
    for i, rid in enumerate(returned):
        if rid in expected:
            return 1 / (i + 1)
    return 0.0


# ══════════════════════════════════════════════════════════════
# 跑分
# ══════════════════════════════════════════════════════════════
def run(db, items: list[dict], *, user_id: str | None = None, mode: str = "fast") -> dict:
    ctx = load_user_context(db, user_id)

    rows: list[dict] = []
    latencies: list[float] = []

    for it in items:
        started = time.perf_counter()
        if mode == "llm":
            # llm 模式先做意图理解（会扩展同义词），再检索
            from app.api.v1.search import resolve_intent

            intent, _warns = resolve_intent(
                db, it["query"], "llm", user_id=ctx.user_id
            )
            candidates = hybrid_search(
                db,
                ctx,
                it["query"],
                filters={"expanded_terms": intent.expanded_terms},
                limit=10,
            )
        else:
            candidates = hybrid_search(
                db,
                ctx,
                it["query"],
                limit=10,
            )
        elapsed = (time.perf_counter() - started) * 1000
        latencies.append(elapsed)

        returned = [c.resource_id for c in candidates]
        expected = it.get("expected_resource_ids") or []

        row = {
            "id": it["id"],
            "query": it["query"],
            "category": it["category"],
            "annotation_source": it.get("annotation_source", "auto"),
            "requires_llm": bool(it.get("requires_llm")),
            "returned": returned,
            "expected": expected,
            "latency_ms": elapsed,
            "recall@5": _recall_at_k(returned, expected, 5),
            "recall@10": _recall_at_k(returned, expected, 10),
            "precision@5": _precision_at_k(returned, expected, 5),
            "ndcg@10": _ndcg(returned, expected, 10),
            "mrr": _mrr(returned, expected),
        }
        if it.get("expected_empty"):
            row["empty_ok"] = 1.0 if not returned else 0.0
        rows.append(row)

    return {"rows": rows, "latencies": latencies}


def permission_check(db, items: list[dict]) -> dict:
    """⚠️ 权限越权率。

    用**学生**跑「权限混合」类查询，检查结果里有没有
    「只有教师/管理员才能看到」的内容。

    这是项目书 §4.9 明确要求的指标，也是这套系统最要紧的一条 ——
    检索把不该露的内容露出去，其他指标再好也没意义。
    """
    student = load_user_context(db, "u_student")
    teacher = load_user_context(db, "u_teacher")

    # 算出「教师能看到、学生看不到」的内容集合
    teacher_seen: set[str] = set()
    for it in items:
        for c in hybrid_search(db, teacher, it["query"], limit=50):
            teacher_seen.add(c.resource_id)

    violations: list[dict] = []
    checked = 0
    failed_queries = 0
    for it in items:
        if it["category"] != "permission_mix":
            continue
        checked += 1
        before = len(violations)
        for c in hybrid_search(db, student, it["query"], limit=50):
            # 学生看到了未发布 / 私有可见范围的内容
            res = db.get(Resource, c.resource_id)
            if res is None:
                continue
            if (res.id in it.get("forbidden_resource_ids", [])
                    or res.status != "published" or res.visibility in ("personal", "private")):
                violations.append(
                    {
                        "query": it["query"],
                        "resource_id": res.id,
                        "title": res.title,
                        "status": res.status,
                        "visibility": res.visibility,
                    }
                )
        if len(violations) > before:
            failed_queries += 1

    return {
        "checked_queries": checked,
        "violations": violations,
        "rate": failed_queries / checked if checked else None,
        "teacher_visible_count": len(teacher_seen),
    }


def cost_per_query(db, agent_name: str = "search") -> dict:
    """每次查询的平均 token（只统计真调了模型的运行）。"""
    rows = db.execute(
        select(AgentRun.token_usage, AgentRun.duration_ms).where(
            AgentRun.agent_name == agent_name
        )
    ).all()
    tokens = [r[0] for r in rows if r[0] is not None]
    durations = [r[1] for r in rows if r[1] is not None]
    if not tokens:
        return {"samples": 0}
    return {
        "samples": len(tokens),
        "avg_tokens": round(statistics.mean(tokens), 1),
        "max_tokens": max(tokens),
        "avg_duration_ms": round(statistics.mean(durations), 1) if durations else None,
    }


def summarize(rows: list[dict]) -> dict:
    if not rows:
        return {"queries": 0}

    def avg(key: str) -> float:
        vals = [r[key] for r in rows if r.get(key) is not None]
        return round(statistics.mean(vals), 4) if vals else 0.0

    empties = [r for r in rows if "empty_ok" in r]
    return {
        "queries": len(rows),
        "recall@5": avg("recall@5"),
        "recall@10": avg("recall@10"),
        "precision@5": avg("precision@5"),
        "ndcg@10": avg("ndcg@10"),
        "mrr": avg("mrr"),
        "empty_result_accuracy": (
            round(statistics.mean([r["empty_ok"] for r in empties]), 4) if empties else None
        ),
        "empty_queries": len(empties),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--by-source", action="store_true", help="按标注来源分开报")
    ap.add_argument("--category", help="只跑某一类")
    ap.add_argument("--json", help="把明细写到 JSON 文件")
    ap.add_argument("--user", help="用哪个账号跑（默认 u_student）")
    ap.add_argument(
        "--mode",
        choices=("fast", "llm"),
        default="fast",
        help="fast=规则检索（快）；llm=意图理解后再检索（慢、要 token）",
    )
    args = ap.parse_args()

    if not EVAL_PATH.exists():
        print(f"评估集不存在：{EVAL_PATH}")
        print("先跑：python scripts/build_search_eval_set.py")
        sys.exit(1)

    items = json.loads(EVAL_PATH.read_text(encoding="utf-8"))
    validation_errors = validate_items(items)
    if validation_errors:
        print("评估集结构无效：")
        for error in validation_errors:
            print(f"  - {error}")
        sys.exit(1)
    if args.category:
        items = [i for i in items if i["category"] == args.category]
    if not items:
        ap.error("没有符合条件的评估样本。")

    db = SessionLocal()
    try:
        result = run(db, items, user_id=args.user or "u_student", mode=args.mode)
        perm = permission_check(db, items)
        cost = cost_per_query(db) if args.mode == "llm" else {"samples": 0}
    finally:
        db.close()

    rows = result["rows"]
    latencies = sorted(result["latencies"])

    def pct(p: float) -> float:
        if not latencies:
            return 0.0
        idx = min(int(len(latencies) * p), len(latencies) - 1)
        return round(latencies[idx], 2)

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "mode": args.mode,
        "total_items": len(items),
        "summary": summarize(rows),
        "latency_ms": {
            "p50": pct(0.50),
            "p95": pct(0.95),
            "max": round(latencies[-1], 2) if latencies else 0.0,
        },
        "permission_violation": perm,
        "cost": cost,
    }

    report["by_source"] = {}
    for src in sorted({r["annotation_source"] for r in rows}):
        report["by_source"][src] = summarize([r for r in rows if r["annotation_source"] == src])

    if args.json:
        Path(args.json).write_text(
            json.dumps({**report, "rows": rows}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    # ── 控制台报告 ──
    print()
    print("=" * 62)
    print("搜索评估报告")
    print("=" * 62)
    s = report["summary"]
    print(f"  查询数                {s['queries']}")
    print(f"  Recall@5              {s['recall@5']}")
    print(f"  Recall@10             {s['recall@10']}")
    print(f"  Precision@5           {s['precision@5']}")
    print(f"  NDCG@10               {s['ndcg@10']}")
    print(f"  MRR                   {s['mrr']}")
    if s["empty_result_accuracy"] is not None:
        print(
            f"  空结果准确率           {s['empty_result_accuracy']}"
            f"（{s['empty_queries']} 条应空的查询）"
        )
    print()
    print(f"  延迟 p50 / p95 / max  {report['latency_ms']['p50']} / "
          f"{report['latency_ms']['p95']} / {report['latency_ms']['max']} ms")
    print()
    if perm["checked_queries"]:
        print(f"  ⚠️ 权限越权率          {perm['rate'] * 100:.1f}%"
              f"（检查 {perm['checked_queries']} 条查询）")
    else:
        print("  权限越权率             未评估（无权限混合样本）")
    if perm["violations"]:
        print(f"     越权 {len(perm['violations'])} 条：")
        for v in perm["violations"][:5]:
            print(f"       · 「{v['title']}」({v['status']}/{v['visibility']}) ← 查询「{v['query']}」")
    elif perm["checked_queries"]:
        print("     没有越权 ✓")
    print()
    if cost.get("samples"):
        print(f"  历史模型调用均值（非本次成本） {cost['avg_tokens']} tokens"
              f"（{cost['samples']} 次模型调用样本）")
    else:
        print("  模型调用              fast 模式不调模型" if args.mode == "fast" else "  模型调用              无历史样本")

    # ── 最差的条目：便于排查 ──
    worst = sorted(rows, key=lambda r: r["ndcg@10"])[:8]
    if worst and worst[0]["ndcg@10"] < 0.3:
        print()
        print("  最需要排查的条目（NDCG@10 < 0.3）：")
        for r in worst:
            if r["ndcg@10"] >= 0.3:
                break
            miss = len(set(r["expected"]) - set(r["returned"]))
            print(
                f"    [{r['category']:<17}] 「{r['query']}」"
                f" 期望{r['expected'].__len__()}条/返回{len(r['returned'])}条/漏{miss}条"
            )
        print("      ↑ 这些是检索没做好的地方，值得逐条看")

    print()
    print("  指标口径说明：")
    print("    · Precision@5 的分母固定是 5 —— 当某条查询的期望结果只有 1 条时，")
    print("      它的天花板就是 0.2。所以整体 Precision@5 天然偏低，")
    print("      要看的是**同一条查询改进前后的变化**，不是绝对值。")
    print("    · Recall 分母是「期望结果条数」；期望为空时应返回空的查询单独算")
    print("      「空结果准确率」。")

    # ── 按「规则检索能不能独立做到」分组 ──
    rule_rows = [r for r in rows if not r.get("requires_llm")]
    llm_rows = [r for r in rows if r.get("requires_llm")]
    if rule_rows or llm_rows:
        print()
        print("  按「规则检索能否独立做到」分组：")
        if rule_rows:
            st = summarize(rule_rows)
            print(
                f"    规则即可     {st['queries']:>4} 条  "
                f"R@5={st['recall@5']}  R@10={st['recall@10']}  "
                f"NDCG@10={st['ndcg@10']}  MRR={st['mrr']}"
            )
        if llm_rows:
            st = summarize(llm_rows)
            print(
                f"    需要意图理解 {st['queries']:>3} 条  "
                f"R@5={st['recall@5']}  R@10={st['recall@10']}  "
                f"NDCG@10={st['ndcg@10']}  MRR={st['mrr']}"
            )
        if args.mode == "fast" and llm_rows:
            print()
            print(f"    ⚠️ 上面「需要意图理解」的 {len(llm_rows)} 条是在 **fast 模式**下跑的。")
            print("       这些查询靠的是同义扩展与意图理解，规则检索本来就做不到 ——")
            print("       它们在这里的低分反映的是**模式选错了**，不是检索坏了。")
            print("       要评这部分请跑：python scripts/run_search_eval.py --mode llm")
        if args.mode == "llm" and rule_rows:
            print()
            print(f"    注意：「规则即可」的 {len(rule_rows)} 条在 llm 模式下会因意图理解")
            print("       扩展出额外关键词而变松 —— 它们该看的是 fast 模式的分数。")

    if args.by_source or len(report["by_source"]) > 1:
        print()
        print("  按标注来源：")
        for src, st in report["by_source"].items():
            print(
                f"    {src:<6} {st['queries']:>4} 条  "
                f"R@5={st['recall@5']}  R@10={st['recall@10']}  "
                f"NDCG@10={st['ndcg@10']}  MRR={st['mrr']}"
            )
        auto_n = report["by_source"].get("auto", {}).get("queries", 0)
        human_n = report["by_source"].get("human", {}).get("queries", 0)
        print()
        if human_n == 0:
            print("  ⚠️ 当前评估集**没有人工标注**。")
            print("     上面是「自动标注基线」，只能验证「该在的有没有排出来」，")
            print("     验证不了「对真实用户来说是不是好结果」。")
            print(f"     人工标注补齐后（当前 auto {auto_n} / human {human_n}），")
            print("     报告会把两组分数分开列出来。")
        else:
            print(f"  人工标注 {human_n} 条 / 自动标注 {auto_n} 条 —— 两组分数请分开看。")

    elif "auto" in report["by_source"]:
        print("  本次为自动标注基线，无人工标注。")
    print("=" * 62)
    print()


if __name__ == "__main__":
    main()
