"""账号恢复、教师资格确认、隐私设置（V1.0 M16）。

三张表放在一起，因为它们都是「账号」这条线上的东西：

- `password_reset_requests`：忘记密码 → 登记申请 → 管理员核验后发一次性码
  → 用码改密。**没有邮件服务**，所以码由管理员线下交给本人（试点做法）。
- `teacher_confirmations`：教师资格确认 —— 学生提交（工号 / 院系 / 说明）
  → 管理员确认 → 授予 teacher 基础角色。注册一律 student（D1），
  教师身份只能走这条路或管理员直接授予。
- `user_privacy_settings`：隐私开关，每项都要有真实生效点，不存「摆设字段」。
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class PasswordResetRequest(Base):
    """账号恢复申请。

    status: pending（待核验）→ approved（已发码，码 30 分钟有效）→ used（已改密）
            或 rejected（管理员拒绝）。
    码只存哈希（bcrypt），明文只在批准那一刻返回一次。
    """

    __tablename__ = "password_reset_requests"
    __table_args__ = (Index("ix_password_reset_user_status", "user_id", "status"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    code_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    code_expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    requested_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.now)
    reviewed_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class TeacherConfirmation(Base):
    """教师资格确认申请。

    status: pending → approved / rejected。
    通过后授予 `teacher` 基础角色并通知本人（复用 notifications）。
    """

    __tablename__ = "teacher_confirmations"
    __table_args__ = (Index("ix_teacher_confirmations_user_status", "user_id", "status"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    teacher_no: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    department: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    review_note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    reviewed_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.now)


class UserPrivacySetting(Base):
    """隐私设置。没有行 = 默认全开（向后兼容）。

    三个开关都有真实生效点：
    - `allow_teacher_remind`：关掉后教师「提醒确认展示范围」会被拒
    - `show_in_member_list`：关掉后小组「成员列表」里显示「匿名成员」
    - `allow_case_recommend`：关掉后教师推荐我的案例会被拒
    """

    __tablename__ = "user_privacy_settings"

    user_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    allow_teacher_remind: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    show_in_member_list: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    allow_case_recommend: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=datetime.now, onupdate=datetime.now
    )
