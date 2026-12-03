"""pytest 全局配置。

## collect_ignore

```tests/test_semantics_m1run.py`` 与 ```tests/test_semantics_tmp.py`` 是
2026-12-01 调试 M1 时留下的临时副本 —— 它们是 WorkBuddy「写过的文件即被独占锁定」
机制的产物，在当前会话里无法删除（删除/改名被内核过滤拦截）。

如果让 pytest 收集它们，同一组用例会跑两遍，其中一份还带着已修复缺陷的
xfail 标记，会报出并不存在的失败。因此在这里排除。

**WorkBuddy 重启、锁解除后，删掉这两个文件并把本文件的 collect_ignore 段一起去掉。**
"""

collect_ignore = [
    "tests/test_semantics_m1run.py",
    "tests/test_semantics_tmp.py",
]
