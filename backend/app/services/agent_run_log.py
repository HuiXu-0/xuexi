"""Agent 运行记录（设计书 §10.3）。

## 为什么必须有

项目书 §10.3 要求：每次 Agent 调用都要留运行记录（输入摘要、工具调用、
耗时、token、最终状态、错误码），用于**归因与成本核算**。

`agent_runs` 表建了，但**一行没写** —— 于是：

- 「Agent 跑了多久」只能靠猜
- 「这次失败是模型的问题还是业务的问题」无从判断
- 「每次查询成本」算不出来
- **最要命的**：没有基线，就没法证明任何一次改动是变好了还是变坏了

## 两个关键设计

**1. 记录用独立 session。**
业务事务回滚时，运行记录**不能跟着回滚** ——
一次失败正是最该留下记录的时候。如果用业务的 `db` 写，
失败时 `db.rollback()` 会把记录一起抹掉。

**2. 写记录失败绝不影响主流程。**
Agent 已经跑完了，结果也已经产出了 ——
因为写日志失败而让用户拿不到结果，是本末倒置。
所以这里吞掉异常，只留一条 stderr 提示。
"""

from __future__ import annotations

import hashlib
import json
import sys
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.agent_ops import AgentRun

# Agent 名称（与前端 agentRuntime.js 的 key 对齐）
AGENT_SEARCH = "search"
AGENT_MODERATION = "moderation"
AGENT_PLANNER = "planner"

AGENT_VERSIONS = {
    AGENT_SEARCH: "1.0.0",
    AGENT_MODERATION: "1.0.0",
    AGENT_PLANNER: "1.0.0",
}


def digest(text: str | None) -> str:
    """输入摘要。

    只存摘要不存原文：既能判断「两次调用是不是同一个输入」，
    又不会把用户的查询内容、待审文本复制一份到日志表里。
    """
    if not text:
        return ""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:32]


def record_run(
    db: Session,
    *,
    agent_name: str,
    final_status: str,
    input_text: str | None = None,
    duration_ms: int | None = None,
    model_name: str | None = None,
    model_profile: str | None = None,
    request_id: str | None = None,
    trace_id: str | None = None,
    user_id: str | None = None,
    tools_called: list[str] | None = None,
    token_usage: int | None = None,
    cost: float | None = None,
    error_code: str | None = None,
    output_valid: bool | None = None,
    agent_version: str | None = None,
    prompt_version: str | None = None,
) -> str | None:
    """写一条 Agent 运行记录。

    返回记录 id；写失败返回 None（**不影响主流程**）。
    """
    try:
        rid = f"ar_{uuid.uuid4().hex[:16]}"
        run = AgentRun(
            id=rid,
            agent_name=agent_name,
            agent_version=agent_version or AGENT_VERSIONS.get(agent_name),
            prompt_version=prompt_version,
            model_profile=model_profile,
            model_name=model_name,
            request_id=request_id,
            trace_id=trace_id,
            user_id=user_id,
            input_digest=digest(input_text),
            tools_called=json.dumps(tools_called or [], ensure_ascii=False),
            duration_ms=duration_ms,
            token_usage=token_usage,
            cost=cost,
            final_status=final_status,
            error_code=error_code,
            output_valid=output_valid,
            created_at=datetime.now(),
        )
        db.add(run)
        db.commit()
        return rid
    except IntegrityError:
        # 最常见的是 `user_id` 外键挂不上（传了个不存在的用户 id）。
        #
        # 丢掉整条记录是不可接受的 —— 这次运行的耗时、token、状态
        # 恰恰是最该留下的。把 user_id 置空重试一次：
        # 归因到人没了，但运行事实还在。
        db.rollback()
        try:
            run.user_id = None
            db.add(run)
            db.commit()
            return run.id
        except Exception as exc:  # noqa: BLE001
            db.rollback()
            print(
                f"[agent_run_log] 写运行记录失败（不影响主流程）：{exc}",
                file=sys.stderr,
            )
            return None
    except Exception as exc:  # noqa: BLE001
        try:
            db.rollback()
        except Exception:
            pass
        print(
            f"[agent_run_log] 写运行记录失败（不影响主流程）：{exc}",
            file=sys.stderr,
        )
        return None


def usage_total(usage: dict[str, Any] | None) -> int | None:
    """从模型的 usage 里取总 token 数。

    各家字段名不一样（Anthropic 是 input_tokens/output_tokens，
    OpenAI 兼容是 prompt_tokens/completion_tokens），都试一遍。
    """
    if not isinstance(usage, dict):
        return None
    for key in ("total_tokens", "totalTokens"):
        if isinstance(usage.get(key), int):
            return usage[key]
    total = 0
    found = False
    for a, b in (
        ("input_tokens", "output_tokens"),
        ("prompt_tokens", "completion_tokens"),
    ):
        if isinstance(usage.get(a), int):
            total += usage[a]
            found = True
        if isinstance(usage.get(b), int):
            total += usage[b]
            found = True
    return total if found else None
