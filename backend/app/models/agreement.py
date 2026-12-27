"""用户同意的协议版本记录（R05 遗留 / V1.0 M19-M20 合规）。

产品要求注册时勾选「我已阅读平台的内容规则与隐私说明」（`agreement=True`）。
早前只校验了这个布尔值、**没有记录同意了哪一版** —— 一旦协议文本修改，
无法证明某个账号同意的是修改前还是修改后的版本，发布时也答不出
「用户同意的是哪一版协议」。

这里按 (user_id, version) 记一条：谁、在什么时候、同意了哪一版。
版本号来自配置 `AGREEMENT_VERSION`；改版时把配置改成新值，老用户下次
重新确认时新增一条记录（不覆盖旧记录，保留同意历史）。
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class UserAgreement(Base):
    __tablename__ = "user_agreements"
    __table_args__ = (
        UniqueConstraint("user_id", "version", name="uq_user_agreement_version"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    # 协议版本号，来自配置 AGREEMENT_VERSION（如 v1）
    version: Mapped[str] = mapped_column(String(32), nullable=False)
    agreed_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.now)
