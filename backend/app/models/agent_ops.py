"""Agent 运行与反馈的模型。

**这两张表此前只有 SQL、没有 ORM 模型** —— `scripts/schema.sql` 里建了
`agent_feedback` 与 `agent_runs`，但 `app/models/` 里没有对应类。

后果有两个：

1. 管理端「Agent 运行」「用户反馈」两个页面只能读前端静态数据 ——
   真实运行记录与反馈一条都看不到。
2. `Base.metadata.drop_all()` 不知道这两张表，于是它们留在测试库里，
   而它们的外键指向 `resources` / `users` ——
   删 `resources` 时被拦下来：
   「Cannot drop table 'resources' referenced by a foreign key constraint
   'fk_embedding_resource' on table 'resource_embedding_chunks'」
   （`resource_embedding_chunks` 同样缺模型，见 `embedding.py` 缺失的同类问题。）

补上模型，管理端那两个页面才有真实数据可读。
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class AgentFeedback(Base):
    """用户对 Agent 判定的反馈。

    设计书 §12.3：反馈要能被分诊（triage），处理结论与原因码都要留痕。
    """

    __tablename__ = "agent_feedback"
    __table_args__ = (
        Index("ix_feedback_agent", "agent_name", "status"),
        Index("ix_feedback_target", "target_type", "target_id"),
        Index("ix_feedback_rule", "matched_rule_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    agent_name: Mapped[str] = mapped_column(String(32), nullable=False)
    run_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    request_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    user_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    target_type: Mapped[str] = mapped_column(String(32), nullable=False)
    target_id: Mapped[str] = mapped_column(String(64), nullable=False)
    # feedback_type：false_positive / false_negative / wrong_reason / other
    feedback_type: Mapped[str] = mapped_column(String(32), nullable=False)
    reason_code: Mapped[str] = mapped_column(String(32), nullable=False)
    reason_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    matched_rule_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    rule_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    severity: Mapped[str] = mapped_column(String(16), nullable=False, default="low")
    # status：new / triaged / resolved / rejected
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="new")
    triaged_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    triaged_at: Mapped[datetime | None] = mapped_column(nullable=True)
    resolution_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(nullable=False, default=datetime.now)


class AgentRun(Base):
    """Agent 的一次运行记录。

    设计书 §10.3：每次 Agent 调用都要留运行记录（输入摘要、工具调用、
    耗时、token、最终状态、错误码），用于归因与成本核算。
    """

    __tablename__ = "agent_runs"
    __table_args__ = (
        Index("ix_runs_agent", "agent_name", "created_at"),
        Index("ix_runs_request", "request_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    agent_name: Mapped[str] = mapped_column(String(32), nullable=False)
    agent_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    prompt_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    model_profile: Mapped[str | None] = mapped_column(String(64), nullable=True)
    model_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    request_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    trace_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    user_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    input_digest: Mapped[str | None] = mapped_column(String(64), nullable=True)
    tools_called: Mapped[str | None] = mapped_column(Text, nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    token_usage: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cost: Mapped[float | None] = mapped_column(Float, nullable=True)
    final_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    output_valid: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    created_at: Mapped[datetime] = mapped_column(nullable=False, default=datetime.now)


class AgentPromptVersion(Base):
    """三个 Agent 的系统提示词版本（只追加、不覆盖旧版）。"""

    __tablename__ = "agent_prompt_versions"
    __table_args__ = (
        UniqueConstraint("agent_key", "version", name="uq_agent_prompt_version"),
        Index("ix_agent_prompt_agent_created", "agent_key", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    agent_key: Mapped[str] = mapped_column(String(32), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    system_prompt: Mapped[str] = mapped_column(Text, nullable=False)
    change_reason: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    created_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.now)


class AgentConfig(Base):
    """Agent 的平台级运行配置（适用范围、置信度阈值、启停）。

    这些是**平台配置** —— 管理员在管理端调了之后必须真的生效，
    不能刷新一下就回到前端写死的默认值。所以要有服务端存储。
    """

    __tablename__ = "agent_configs"

    agent_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    threshold: Mapped[float] = mapped_column(Float, nullable=False, default=0.5)
    scope: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=datetime.now, onupdate=datetime.now
    )
