"""站内通知模型（设计书 §10.5 / V1.0 M16）。

设计书 §10.5 要求「审核结论、入组结果、公告等要送达正确用户」。
早前 SiteHeader 的通知弹层只有一句静态提示 —— 用户提交后不知道结果，
只能自己去各页面翻。这张表让结果真能「送达」。

两个约束：
- 「重复操作不重复发」：`dedupe_key` + `UNIQUE(user_id, dedupe_key)`。
  同一条入组申请、同一篇公告、同一个审核结果，对同一用户只发一次。
- 「撤权后不可继续访问」：`link` 只是前端路由，访问时照样过一遍权限
  （公告要组成员、审核要看内容可见范围……）。通知不是权限后门。
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class Notification(Base):
    __tablename__ = "notifications"
    __table_args__ = (
        UniqueConstraint("user_id", "dedupe_key", name="uq_notification_dedupe"),
        Index("ix_notifications_user_created", "user_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    # join_request_result / group_notice / moderation_result / appeal_result
    # / report_result / authorization_remind
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False, default="")
    link: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    ref_type: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    ref_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    dedupe_key: Mapped[str | None] = mapped_column(String(160), nullable=True)
    read_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.now)
