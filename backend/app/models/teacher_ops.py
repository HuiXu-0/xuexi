"""教师端专用模型。

这一组模型对应**教师端五个页面**的数据来源，此前它们只存在于前端的
静态数据文件里（`src/data/teacher.js`、`src/stores/demo.js`）：

    ForumJoinRequest            学习小组的加入申请
    TeacherNotice               教师发布的官方通知
    TeacherQuestion             学生向教师提出的问题
    ResourceCaseAuthorization   学生对案例展示范围的确认记录（§6.3.3）

为什么单独建文件而不是塞进别的模块：
`forum_join_requests` 属于论坛域（论坛小组），另三张是教师端独有的。
拆开是为了让「论坛域」和「教师端域」的边界保持清楚 ——
M3 给论坛补读接口时就是因为 forum_groups 的归属没理顺才返工过一次。

**§6.3.3 的约束要落到数据上**：教师只能查看确认记录，不能代替学生确认
或扩大范围。所以这张表里没有「操作人」字段 —— 确认只能由学生发起，
教师端的动作只有「提醒学生确认」。
"""

from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class ForumJoinRequest(Base):
    """学习小组的加入申请。

    加入策略（join_mode）决定申请的去向：

        open    —— 直接加入，不需要申请
        approve —— 需要小组负责人批准
        course  —— 需要任课教师批准
        invite  —— 需要邀请码

    只有后两种会产生申请记录。
    """

    __tablename__ = "forum_join_requests"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    group_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("forum_groups.id", ondelete="CASCADE"), nullable=False
    )
    applicant_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    applicant_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="pending"
    )  # pending / approved / rejected
    handled_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    handled_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=datetime.now
    )

    __table_args__ = (
        Index("ix_join_requests_group", "group_id"),
        Index("ix_join_requests_status", "status"),
    )


class TeacherNotice(Base):
    """教师发布的官方通知。

    与 `resource_official_notices`（竞赛等资源的官方公告）不是一回事：
    后者是资源扩展表里的一条记录，前者是教师面向学生发布的通知。
    """

    __tablename__ = "teacher_notices"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    group_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("forum_groups.id", ondelete="CASCADE"), nullable=True, index=True
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    publisher: Mapped[str | None] = mapped_column(String(128), nullable=True)
    publisher_unit: Mapped[str | None] = mapped_column(String(128), nullable=True)
    body: Mapped[str | None] = mapped_column(Text, nullable=True)
    importance: Mapped[str] = mapped_column(
        String(32), nullable=False, default="normal"
    )  # normal / important / urgent
    visibility: Mapped[str] = mapped_column(
        String(32), nullable=False, default="campus"
    )  # private / campus / public
    pinned: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    state: Mapped[str] = mapped_column(
        String(32), nullable=False, default="published"
    )  # draft / published / expired
    changes: Mapped[str | None] = mapped_column(Text, nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=datetime.now
    )

    __table_args__ = (Index("ix_teacher_notices_state", "state"),)


class TeacherQuestion(Base):
    """学生向教师提出的问题。

    状态：open（待回复）/ answered（已回复）/ closed（已关闭）。
    """

    __tablename__ = "teacher_questions"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    kind: Mapped[str] = mapped_column(String(32), nullable=False, default="ask")
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    body: Mapped[str | None] = mapped_column(Text, nullable=True)
    asker_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    asker_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    group_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    group_title: Mapped[str | None] = mapped_column(String(255), nullable=True)
    priority: Mapped[str] = mapped_column(
        String(32), nullable=False, default="normal"
    )  # low / normal / high
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="open")
    due_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    answered_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    answer: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=datetime.now
    )

    __table_args__ = (Index("ix_teacher_questions_status", "status"),)


class ResourceCaseAuthorization(Base):
    """学生对**案例展示范围**的确认记录（设计书 §6.3.3）。

    §6.3.3：「平台应保存学生对具体展示范围的确认记录。」
    §6.3.4：「学生授权范围是最终公开范围的上限。」

    `sections` 存各章节的可见性（JSON 文本），
    `state` 是整体状态：pending（待确认）/ accepted（已确认）/ partial（部分确认）。

    **这张表没有「代确认人」字段** —— 教师只能查看和提醒，
    不能替学生确认或扩大范围（§6.3.3）。这不是遗漏，是设计约束。
    """

    __tablename__ = "resource_case_authorizations"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    case_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("resources.id", ondelete="CASCADE"),
        nullable=False,
    )
    requested_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    case_title: Mapped[str | None] = mapped_column(String(255), nullable=True)
    student_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    sections: Mapped[str] = mapped_column(Text, nullable=False, default="")
    state: Mapped[str] = mapped_column(
        String(32), nullable=False, default="pending"
    )  # pending / accepted / partial / revoked
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=datetime.now, onupdate=datetime.now
    )

    __table_args__ = (Index("ix_case_auth_case", "case_id"),)
