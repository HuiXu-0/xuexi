"""环境能力配置（批次 1：统一能力开关）。

前端不再各处读 `import.meta.env.DEV` 猜功能开关；启动后从后端读取当前环境
实际允许的功能，再叠加本人角色/能力位与对象状态。读取失败时前端关闭可选写入、
保留基础阅读。这里只返回“环境级”开关，不包含任何用户隐私或密钥。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from app.core.config import get_settings

router = APIRouter(prefix="/api/config", tags=["config"])


@router.get("/features")
def get_features() -> dict[str, Any]:
    """当前部署环境开放的功能位（公开，不含用户信息）。"""
    s = get_settings()
    local = s.local_mode
    return {
        "self_registration": bool(local or s.allow_self_registration),
        "show_demo_accounts": bool(local or s.allow_seed_accounts),
        # 以下写入能力沿用现有服务端限制：非本地/试点环境暂不开放
        "forum_posting": bool(local),
        "case_submission": bool(local),
        "competition_submission": bool(local),
        "case_recommendation": bool(local),
        "join_policy_invite": bool(local),
        "join_policy_course": bool(local),
        "admin_ops": bool(local),
        # 批次 5 分项开关：独立关闭即可回退，不影响基础阅读
        "long_form_editor": bool(s.feature_long_form_editor),
        "reading_history": bool(s.feature_reading_history),
        "planner_generation": bool(s.feature_planner_generation),
        "forum_discussion": bool(s.feature_forum_discussion),
        "related_recommendations": bool(s.feature_related_recommendations),
        "agreement_version": s.agreement_version,
    }
