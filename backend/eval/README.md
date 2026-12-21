# 搜索评估集标注规范

`search_eval_set.json` 同时允许自动标注与人工标注，跑分必须按来源分开看。
当前记录仍然是自动标注；这份说明没有把它们升级成人工评测。

## 人工标注条目

每条人工标注至少要有这些字段：

```json
{
  "id": "q-human-001",
  "query": "我想找一份适合初学者的嵌入式项目复盘",
  "category": "natural_goal",
  "expected_resource_ids": ["case_case-a"],
  "expected_empty": false,
  "annotation_source": "human",
  "annotator": "标注人或稳定匿名代号",
  "annotated_at": "2026-12-20",
  "note": "该案例确有完整项目过程，且适合初学者；其他同类资源不符合复盘要求。",
  "requires_llm": true
}
```

- `expected_resource_ids` 只放人工判断相关的真实资源 ID，不按标题关键词自动推导。
- 无结果查询应使用空数组并设置 `expected_empty: true`。
- 权限混合查询只把当前测试身份有权看到且确实相关的资源列入期望结果；越权目标不要放进去。
- `note` 写判断依据，避免只写“相关”或“符合”。
- `annotator` 和 `annotated_at` 用于追溯标注来源；日期格式固定为 `YYYY-MM-DD`。
- 评估集不保存用户输入或个人数据。样本应是可公开复核的查询表达。

## 维护与跑分

先运行 `python scripts/validate_search_eval_set.py`。跑分脚本也会在开始前校验结构。

`python scripts/build_search_eval_set.py` 会重建自动样本，同时保留所有人工样本。
加 `--append` 时会保留已有自动样本并只追加尚不存在的自动查询。

用 `python scripts/run_search_eval.py --by-source` 分开查看 `human` 与 `auto`。
只有 `human` 组可以称为人工标注评估；两组样本不能合并成一个“准确率”对外报告。
