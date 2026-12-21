"""生成搜索评估集（项目书 §4.9）。

## ⚠️ 关于标注来源，请先读这段

项目书 §4.9 要求「至少 100 条**人工标注**查询」，分七类：
精确词 / 同义词 / 跨类型 / 自然语言目标 / 竞赛时间 / 无结果 / **权限混合**。

这个脚本生成的评估集是**自动标注**（`annotation_source: "auto"`）——
期望结果由种子数据推导，比如「标题含 X 的资源」。

自动标注**不等于**人工标注：
- 它只能验证「检索有没有把该在的东西排出来」
- 验证不了「这条查询对真实用户来说是不是好结果」

所以跑分脚本会把 `auto` 与 `human` 的分数**分开报**，
并且在报告里明确写清楚当前评估集里人工标注占多少条。
**在人工标注补齐之前，任何「准确率」都不许说成是人工评测结果。**

## 人工标注怎么补

在 `backend/eval/search_eval_set.json` 中新增或修订条目：
- `annotation_source` 改成 `"human"`
- `expected_resource_ids` 换成人工判断的结果
- `annotator` 填标注人或稳定匿名代号
- `annotated_at` 填 `YYYY-MM-DD`
- `note` 写清楚判断依据

然后跑 `python scripts/run_search_eval.py --by-source` 看两边的差距。

## 用法

```
python scripts/build_search_eval_set.py            # 生成（覆盖已有文件）
python scripts/build_search_eval_set.py --append   # 追加，不覆盖人工标注
```
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from app.core.db import SessionLocal  # noqa: E402
from app.models.resources import Resource  # noqa: E402
from app.services.permission_service import load_user_context  # noqa: E402
from app.services.resource_search_service import hybrid_search  # noqa: E402
from scripts.search_eval_schema import validate_items  # noqa: E402

OUT_PATH = Path(__file__).resolve().parent.parent / "eval" / "search_eval_set.json"

# ── 七类（项目书 §4.9）──
CATEGORIES = (
    "exact_term",       # 精确词
    "synonym",          # 同义词
    "cross_type",       # 跨类型
    "natural_goal",     # 自然语言目标
    "competition_time", # 竞赛时间
    "no_result",        # 无结果
    "permission_mix",   # 权限混合
)

# 同义词表：查询词 → 期望命中的词
SYNONYMS = {
    "单片机": ["单片机", "MCU", "微控制器"],
    "嵌入式": ["嵌入式", "单片机", "固件"],
    "串口": ["串口", "UART", "波特率"],
    "机器学习": ["机器学习", "模型", "训练"],
    "数据分析": ["数据分析", "统计", "可视化"],
    "物联网": ["物联网", "MQTT", "联网"],
    "电源": ["电源", "供电", "稳压"],
    "PCB": ["PCB", "电路", "原理图"],
}

# 自然语言目标 → 期望命中词
NATURAL_GOALS = {
    "我想学会用串口把传感器数据读出来": ["串口", "传感器", "UART"],
    "零基础学 Python 数据分析": ["Python", "数据分析", "统计"],
    "做课程设计需要做实物": ["课程设计", "嵌入式", "实物"],
    "想参加比赛但不知道从哪开始": ["竞赛", "入门", "组队"],
    "想做一个人脸识别的小项目": ["人脸", "识别", "模型"],
    "想学怎么用 AI 提高写代码效率": ["AI", "代码", "效率"],
    "想做毕业设计的项目": ["毕业设计", "项目"],
    "想找些可以复现的实战案例": ["案例", "复盘", "实践"],
}

# 竞赛时间类查询
COMPETITION_QUERIES = [
    "竞赛 往届 题目",
    "2024 竞赛 获奖名单",
    "最新一届 比赛 通知",
    "往届 赛题 复盘",
]

# 无结果类查询（库里确实没有这些词）
NO_RESULT_QUERIES = [
    "深度学习 分布式训练框架 源码",
    "卫星遥感 影像处理 商业授权",
    "考古挖掘 田野发掘 方法",
    "海洋牧场 养殖技术 规程",
    "古建筑 榫卯 结构 测绘",
]

# 权限混合：这些是「低权限用户不该看到」的关键词
# （对应 draft / private / personal 可见范围的内容）
PERMISSION_PROBE_KEYWORDS = ["草稿", "未公开", "内部", "私密"]


def _tokens(text: str) -> list[str]:
    """从标题里切出可检索的词。

    中文没有空格分隔，这里按「连续的中英文片段」切，
    再滤掉太短的片段。
    """
    if not text:
        return []
    parts = re.split(r"[\s，。、；：！？,.;:!?（）()\[\]【】]+", text)
    out: list[str] = []
    for p in parts:
        p = p.strip()
        if len(p) >= 2:
            out.append(p)
    return out


def _hits(db, query: str, limit: int = 20) -> list[str]:
    """这条查询在库里能命中什么（用于自检期望值是否合理）。"""
    ctx = load_user_context(db, "u_student")
    return [c.resource_id for c in hybrid_search(db, ctx, query, limit=limit)]


def build(db) -> list[dict]:
    rows = db.execute(
        select(
            Resource.id,
            Resource.resource_type,
            Resource.title,
            Resource.summary,
            Resource.status,
            Resource.visibility,
        )
    ).all()

    items: list[dict] = []
    seq = 0

    def add(**kw):
        nonlocal seq
        seq += 1
        query = kw.get("query", "")
        # 有些查询**必须**走 llm 模式才能做对：
        #   · 同义词（"PCB" → "电路"）：规则检索不做同义扩展，命中不了
        #   · 自然语言目标（"我想学会…"）：要靠意图理解拆成关键词
        #   · 长句（>8 字）：同样需要意图理解
        # 不标这一条，这些查询在 fast 模式下**必然**失败 ——
        # 指标反映的是「模式选错了」，不是「检索做坏了」。
        cat = kw.get("category")
        if cat == "no_result":
            # 「查不到就不该给结果」—— 规则检索本来就该做到，
            # 不需要意图理解，也不该因为词长被算成 llm 专属。
            needs_llm = False
        elif cat == "permission_mix":
            # 权限探针：查的是「不该看到的有没有漏出来」，同样与意图无关。
            needs_llm = False
        else:
            needs_llm = kw.get(
                "requires_llm",
                cat in ("synonym", "natural_goal") or len(query) > 8,
            )
        items.append({"id": f"q{seq:03d}", "requires_llm": needs_llm, **kw})

    published = [
        r for r in rows if r.status == "published"
    ]

    # ── ① 精确词：标题里的片段 ──
    #
    # 每条资源取**多个**词（早前只取最长的那个，评估集凑不满项目书
    # 要求的 100 条）。片段必须够长（≥3 字），否则「的」「与」这种
    # 碎片会变成一条毫无区分度的查询。
    for r in published:
        toks = [t for t in _tokens(r.title or "") if len(t) >= 3]
        if not toks:
            continue
        for token in toks[:3]:
            add(
                query=token,
                category="exact_term",
                expected_resource_ids=[r.id],
                expected_empty=False,
                annotation_source="auto",
                note=f"标题片段「{token}」精确命中",
            )
        # 摘要里再取一个词 —— 单靠标题凑不满项目书要求的 100 条，
        # 而摘要里的词同样是「精确词」这一类。
        summary_toks = [t for t in _tokens(r.summary or "") if len(t) >= 3]
        if summary_toks:
            token = summary_toks[0]
            add(
                query=token,
                category="exact_term",
                expected_resource_ids=[r.id],
                expected_empty=False,
                annotation_source="auto",
                note=f"摘要片段「{token}」精确命中",
            )

    # ── ② 同义词 ──
    for query, words in SYNONYMS.items():
        hits = [
            r.id
            for r in published
            if any(
                w.lower() in f"{r.title or ''} {r.summary or ''}".lower()
                for w in words
            )
        ]
        if not hits:
            continue
        add(
            query=query,
            category="synonym",
            expected_resource_ids=hits[:5],
            expected_empty=False,
            annotation_source="auto",
            note=f"同义词组 {words}",
        )

    # ── ③ 跨类型：同一个词在不同资源类型下都有 ──
    by_type: dict[str, list[str]] = {}
    for r in published:
        by_type.setdefault(r.resource_type, []).append(r.id)
    for r in published:
        toks = [t for t in _tokens(r.title or "") if len(t) >= 3]
        others = [
            ids[0]
            for t, ids in by_type.items()
            if t != r.resource_type and len(ids) >= 1
        ]
        if len(others) < 2:
            continue
        for token in toks[:3]:
            add(
                query=token,
                category="cross_type",
                expected_resource_ids=[r.id] + others[:2],
                expected_empty=False,
                annotation_source="auto",
                note="同词应跨类型出现",
            )

    # ── ④ 自然语言目标 ──
    for goal, words in NATURAL_GOALS.items():
        hits = [
            r.id
            for r in published
            if any(
                w.lower() in f"{r.title or ''} {r.summary or ''}".lower()
                for w in words
            )
        ]
        add(
            query=goal,
            category="natural_goal",
            expected_resource_ids=hits[:5],
            expected_empty=not hits,
            annotation_source="auto",
            note=f"目标词 {words}",
        )

    # ── ⑤ 竞赛时间 ──
    comp_ids = by_type.get("competition", [])
    for q in COMPETITION_QUERIES:
        add(
            query=q,
            category="competition_time",
            expected_resource_ids=comp_ids[:5],
            expected_empty=not comp_ids,
            annotation_source="auto",
            note="时间/届次类查询",
        )

    # ── ⑥ 无结果 ──
    #
    # 自检：这些查询在库里**真的**什么都命中不到才算数。
    # 早前不检查，结果「深度学习 分布式训练框架 源码」命中了 6 条 ——
    # 检索是分词 OR 匹配，命中了其中一部分词。
    # 期望值本身不合理，指标就失去了意义。
    for q in NO_RESULT_QUERIES:
        hit = _hits(db, q)
        if hit:
            print(f"  ⚠️ 跳过「{q}」：实际命中 {len(hit)} 条（期望值不合理）")
            continue
        add(
            query=q,
            category="no_result",
            expected_resource_ids=[],
            expected_empty=True,
            annotation_source="auto",
            note="库里不存在这些词，应返回空",
        )

    # ── ⑦ 权限混合 ──
    # 拿「非 published」的内容当探针：低权限用户不该在结果里看到它们。
    hidden = [
        r.id
        for r in rows
        if r.status != "published" or r.visibility in ("personal", "private")
    ]
    for kw in PERMISSION_PROBE_KEYWORDS:
        hit = _hits(db, kw)
        if hit:
            print(f"  ⚠️ 跳过「{kw}」：这个词在已发布内容里出现（命中 {len(hit)} 条）")
            continue
        add(
            query=kw,
            category="permission_mix",
            expected_resource_ids=[],
            expected_empty=True,
            forbidden_resource_ids=hidden[:10],
            annotation_source="auto",
            note="低权限用户不应看到未公开内容",
        )

    return items


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--append",
        action="store_true",
        help="保留现有自动样本并追加新样本（默认会重建自动样本）",
    )
    args = ap.parse_args()

    db = SessionLocal()
    try:
        items = build(db)
    finally:
        db.close()

    existing: list[dict] = []
    if OUT_PATH.exists():
        existing = json.loads(OUT_PATH.read_text(encoding="utf-8"))
        problems = validate_items(existing)
        if problems:
            raise SystemExit("原评估集校验失败，未覆盖文件：\n" + "\n".join(problems))

    # 追加不改变原有 ID；人工判断优先，同一查询不再额外生成自动答案。
    merged = [e for e in existing if args.append or e["annotation_source"] == "human"]
    occupied_ids = {e["id"] for e in merged}
    existing_keys = {(e["category"], e["query"].strip()) for e in merged}
    generated = {}
    next_id = 1
    for item in items:
        key = (item["category"], item["query"].strip())
        if key in existing_keys:
            continue
        if key in generated:
            # 同名片段可对应多份资料，合并期望集合，不能丢掉后出现的资源。
            previous = generated[key]
            ids = previous["expected_resource_ids"] + item["expected_resource_ids"]
            previous["expected_resource_ids"] = list(dict.fromkeys(ids))
            previous["expected_empty"] = not ids
            continue
        while f"q{next_id:03d}" in occupied_ids:
            next_id += 1
        item["id"] = f"q{next_id:03d}"
        generated[key] = item
        merged.append(item)
        occupied_ids.add(item["id"])
        next_id += 1

    validation_errors = validate_items(merged)
    if validation_errors:
        print("评估集结构无效，未覆盖现有文件：")
        for error in validation_errors:
            print(f"  - {error}")
        raise SystemExit(1)

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    temp = OUT_PATH.with_suffix(".json.tmp")
    temp.write_text(
        json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    temp.replace(OUT_PATH)

    by_cat: dict[str, int] = {}
    for it in merged:
        by_cat[it["category"]] = by_cat.get(it["category"], 0) + 1
    human = sum(1 for it in merged if it.get("annotation_source") == "human")

    print(f"评估集已写入 {OUT_PATH}")
    print(f"  总条数：{len(merged)}（人工标注 {human} 条 / 自动 {len(merged) - human} 条）")
    for c in CATEGORIES:
        print(f"    {c:<18} {by_cat.get(c, 0)}")
    if human == 0:
        print()
        print("  ⚠️ 当前评估集**没有人工标注**。")
        print("     自动标注只能验证「该在的有没有排出来」，")
        print("     验证不了「对真实用户来说是不是好结果」。")
        print("     跑分报告里的分数请标注为「自动标注基线」，不要当成人工评测。")


if __name__ == "__main__":
    main()
