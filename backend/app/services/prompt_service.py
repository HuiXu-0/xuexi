"""Agent 提示词版本服务。

- 默认文案在 `prompt_defaults.py`；首次启动/首次访问时初始化 v1；
- 管理员每次保存/回滚/恢复默认都会生成**新版本**，旧版本永久保留；
- 运行时 `get_active_prompt` 取最新版本；读库失败时回退内置默认文案，
  不让提示词表的问题拖垮三个 Agent。
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.agent_ops import AgentPromptVersion
from app.services.prompt_defaults import DEFAULT_PROMPTS

AGENT_PROMPT_META: dict[str, dict[str, str]] = {
    "search": {
        "name": "搜索 Agent · 意图解析",
        "short_name": "搜索 A",
        "description": "把用户查询解析成结构化意图，用于检索站内真实条目。",
        "note": "只输出 JSON；输出字段清洗与资源权限过滤由服务端固定，不随提示词改变。",
    },
    "moderation": {
        "name": "审核 Agent · 语义风险分析",
        "short_name": "审核 B",
        "description": "对提交的文字内容做初步风险识别，给出 allow / review / reject 建议。",
        "note": "后台启用的语义审核规则会在运行时自动追加在本提示词之后；模型建议仍需人工复核，服务端校验不随提示词改变。",
    },
    "planner": {
        "name": "规划 Agent · 学习计划草案",
        "short_name": "规划 C",
        "description": "根据学习目标、可投入时间和真实资源生成分阶段计划草案。",
        "note": "资源引用、知识路径与服务端校验不随提示词改变；模型只能引用给定的真实资源 ID。",
    },
}

SUPPORTED_AGENTS = tuple(AGENT_PROMPT_META)
MAX_PROMPT_CHARS = 8000
MIN_PROMPT_CHARS = 20


def default_prompt(agent_key: str) -> str:
    return DEFAULT_PROMPTS.get(agent_key, "")


def _validate_agent(agent_key: str) -> str:
    if agent_key not in AGENT_PROMPT_META:
        raise ValueError(f"不支持的 Agent：{agent_key}")
    return agent_key


def validate_prompt_content(content: str) -> str:
    value = (content or "").strip()
    if len(value) < MIN_PROMPT_CHARS:
        raise ValueError(f"提示词至少需要 {MIN_PROMPT_CHARS} 个字符。")
    if len(value) > MAX_PROMPT_CHARS:
        raise ValueError(f"提示词不能超过 {MAX_PROMPT_CHARS} 个字符。")
    return value


def validate_reason(reason: str) -> str:
    value = (reason or "").strip()
    if not value:
        raise ValueError("请填写修改理由。")
    if len(value) > 480:
        raise ValueError("修改理由不能超过 480 个字符。")
    return value


def ensure_default_prompts(db: Session) -> None:
    """为还没有任何版本的 Agent 初始化 v1 默认提示词（幂等）。"""
    added = False
    for agent_key in SUPPORTED_AGENTS:
        exists = db.execute(
            select(func.count())
            .select_from(AgentPromptVersion)
            .where(AgentPromptVersion.agent_key == agent_key)
        ).scalar_one()
        if exists:
            continue
        db.add(
            AgentPromptVersion(
                id=f"ap_{uuid.uuid4().hex[:16]}",
                agent_key=agent_key,
                version=1,
                system_prompt=default_prompt(agent_key),
                change_reason="系统内置默认提示词",
                created_by="system",
                created_at=datetime.now(),
            )
        )
        added = True
    if added:
        db.commit()


def _latest(db: Session, agent_key: str) -> AgentPromptVersion | None:
    return db.execute(
        select(AgentPromptVersion)
        .where(AgentPromptVersion.agent_key == agent_key)
        .order_by(AgentPromptVersion.version.desc())
        .limit(1)
    ).scalars().first()


def get_active_prompt(db: Session, agent_key: str) -> tuple[str, str]:
    """返回 (system_prompt, prompt_version)。失败时回退代码内置默认文案。"""
    default = default_prompt(agent_key)
    if agent_key not in SUPPORTED_AGENTS:
        return default, "default"
    try:
        row = _latest(db, agent_key)
        if row is not None and (row.system_prompt or "").strip():
            return row.system_prompt, f"v{row.version}"
    except Exception:  # noqa: BLE001 —— 读提示词表失败不能拖垮 Agent
        pass
    return default, "default"


def _serialize_meta(agent_key: str) -> dict[str, Any]:
    meta = AGENT_PROMPT_META[agent_key]
    return {
        "agent_key": agent_key,
        "name": meta["name"],
        "short_name": meta["short_name"],
        "description": meta["description"],
        "note": meta["note"],
    }


def list_prompts(db: Session) -> list[dict[str, Any]]:
    ensure_default_prompts(db)
    items: list[dict[str, Any]] = []
    for agent_key in SUPPORTED_AGENTS:
        row = _latest(db, agent_key)
        meta = _serialize_meta(agent_key)
        if row is None:
            items.append(
                {
                    **meta,
                    "version": 1,
                    "version_label": "v1",
                    "system_prompt": default_prompt(agent_key),
                    "default_prompt": default_prompt(agent_key),
                    "change_reason": "系统内置默认提示词",
                    "created_by": "system",
                    "created_at": None,
                    "char_count": len(default_prompt(agent_key)),
                    "max_chars": MAX_PROMPT_CHARS,
                    "is_default": True,
                }
            )
            continue
        items.append(
            {
                **meta,
                "version": row.version,
                "version_label": f"v{row.version}",
                "system_prompt": row.system_prompt,
                "default_prompt": default_prompt(agent_key),
                "change_reason": row.change_reason or "",
                "created_by": row.created_by,
                "created_at": row.created_at.isoformat() if row.created_at else None,
                "char_count": len(row.system_prompt),
                "max_chars": MAX_PROMPT_CHARS,
                "is_default": row.system_prompt.strip() == default_prompt(agent_key).strip(),
            }
        )
    return items


def list_versions(db: Session, agent_key: str) -> list[dict[str, Any]]:
    _validate_agent(agent_key)
    ensure_default_prompts(db)
    rows = db.execute(
        select(AgentPromptVersion)
        .where(AgentPromptVersion.agent_key == agent_key)
        .order_by(AgentPromptVersion.version.desc())
    ).scalars().all()
    active = rows[0].version if rows else 0
    default = default_prompt(agent_key)
    return [
        {
            "version": r.version,
            "version_label": f"v{r.version}",
            "system_prompt": r.system_prompt,
            "change_reason": r.change_reason or "",
            "created_by": r.created_by,
            "created_at": r.created_at.isoformat() if r.created_at else None,
            "char_count": len(r.system_prompt or ""),
            "is_active": r.version == active,
            "is_default": (r.system_prompt or "").strip() == default.strip(),
        }
        for r in rows
    ]


def _create_version(
    db: Session,
    *,
    agent_key: str,
    content: str,
    reason: str,
    created_by: str | None,
) -> AgentPromptVersion:
    _validate_agent(agent_key)
    ensure_default_prompts(db)
    latest = _latest(db, agent_key)
    next_version = (latest.version if latest else 0) + 1
    row = AgentPromptVersion(
        id=f"ap_{uuid.uuid4().hex[:16]}",
        agent_key=agent_key,
        version=next_version,
        system_prompt=content,
        change_reason=reason,
        created_by=created_by,
        created_at=datetime.now(),
    )
    db.add(row)
    db.flush()
    return row


def save_prompt_version(
    db: Session, *, agent_key: str, content: str, reason: str, created_by: str | None
) -> dict[str, Any]:
    content_value = validate_prompt_content(content)
    reason_value = validate_reason(reason)
    ensure_default_prompts(db)
    previous = _latest(db, agent_key)
    row = _create_version(
        db,
        agent_key=agent_key,
        content=content_value,
        reason=reason_value,
        created_by=created_by,
    )
    meta = _serialize_meta(agent_key)
    return {
        **meta,
        "version": row.version,
        "from_version": previous.version if previous else 0,
        "version_label": f"v{row.version}",
        "system_prompt": row.system_prompt,
        "change_reason": row.change_reason,
        "created_by": row.created_by,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "char_count": len(row.system_prompt),
        "is_default": row.system_prompt.strip() == default_prompt(agent_key).strip(),
    }


def rollback_prompt(
    db: Session, *, agent_key: str, target_version: int, reason: str, created_by: str | None
) -> dict[str, Any]:
    _validate_agent(agent_key)
    reason_value = validate_reason(reason)
    ensure_default_prompts(db)
    target = db.execute(
        select(AgentPromptVersion).where(
            AgentPromptVersion.agent_key == agent_key,
            AgentPromptVersion.version == target_version,
        )
    ).scalars().first()
    if target is None:
        raise LookupError(f"找不到 {agent_key} 的 v{target_version} 版本")
    previous = _latest(db, agent_key)
    row = _create_version(
        db,
        agent_key=agent_key,
        content=target.system_prompt,
        reason=f"回滚至 v{target_version}：{reason_value}"[:500],
        created_by=created_by,
    )
    meta = _serialize_meta(agent_key)
    return {
        **meta,
        "version": row.version,
        "version_label": f"v{row.version}",
        "from_version": previous.version if previous else 0,
        "rollback_target": target_version,
        "system_prompt": row.system_prompt,
        "change_reason": row.change_reason,
        "created_by": row.created_by,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "char_count": len(row.system_prompt),
        "is_default": row.system_prompt.strip() == default_prompt(agent_key).strip(),
    }


def reset_prompt_default(
    db: Session, *, agent_key: str, reason: str, created_by: str | None
) -> dict[str, Any]:
    _validate_agent(agent_key)
    reason_value = validate_reason(reason)
    ensure_default_prompts(db)
    content = default_prompt(agent_key)
    previous = _latest(db, agent_key)
    row = _create_version(
        db,
        agent_key=agent_key,
        content=content,
        reason=f"恢复默认：{reason_value}"[:500],
        created_by=created_by,
    )
    meta = _serialize_meta(agent_key)
    return {
        **meta,
        "version": row.version,
        "from_version": previous.version if previous else 0,
        "version_label": f"v{row.version}",
        "system_prompt": row.system_prompt,
        "change_reason": row.change_reason,
        "created_by": row.created_by,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "char_count": len(row.system_prompt),
        "is_default": True,
    }
