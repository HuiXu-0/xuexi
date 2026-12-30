"""资源模型。

设计书 §2.3 的 `LearningResource` 统一资源抽象：
**不意味着所有内容塞进一张宽表**（设计书原文明确说了）。
采用「资源主表 + 各内容类型扩展表」。

受控词表全部对齐设计书 §2.5（并与前端 `src/data/dict.js` 一致，
由 `npm run check:vocab` 校验）：
    content_status  9 项（draft/pending/review/published/returned/hidden/removed/archived/deleted）
    visibility      4 项（private/campus/public/members）
    usage_license   5 项
    difficulty      4 项
    date_certainty  4 项
"""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base


class Resource(Base):
    """资源主表：跨类型共有字段。"""

    __tablename__ = "resources"
    __table_args__ = (
        Index("ix_resources_type_status", "resource_type", "status"),
        Index("ix_resources_visibility", "visibility"),
        Index("ix_resources_updated", "updated_at"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    resource_type: Mapped[str] = mapped_column(String(32), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    # 封面：创作者自定义短标题 / 内置封面模板 / 上传封面地址（三者都可为空）
    cover_title: Mapped[str | None] = mapped_column(String(80), nullable=True)
    cover_template: Mapped[str | None] = mapped_column(String(32), nullable=True)
    cover_url: Mapped[str | None] = mapped_column(String(500), nullable=True)

    author_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    created_by: Mapped[str | None] = mapped_column(String(64), nullable=True)

    # content_status（9 态）
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="draft")
    # visibility（4 态）
    visibility: Mapped[str] = mapped_column(String(32), nullable=False, default="campus")
    # usage_license —— 与 visibility 分离（设计书 §2.5）
    license_code: Mapped[str] = mapped_column(
        String(32), nullable=False, default="all_rights_reserved"
    )

    category_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    difficulty: Mapped[str | None] = mapped_column(String(32), nullable=True)
    language: Mapped[str | None] = mapped_column(String(16), nullable=True)

    published_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=datetime.now, onupdate=datetime.now
    )
    last_verified_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    # source_type：teacher / student / admin / import / official
    source_type: Mapped[str] = mapped_column(String(32), nullable=False, default="student")
    source_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_note: Mapped[str | None] = mapped_column(String(255), nullable=True)

    # content_hash：审核案件绑定内容版本，防止审核旧版本后误放新版本（设计书 §7.3）
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # 工作版本号：作者每次保存修订都会递增（草稿/送审/退回版本的版本号）
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    # 已发布版本号（platform_note 双版本）：NULL 表示尚无已发布版本；
    # 资源主表内容始终是「最近一次通过审核的公开内容」，修订稿存在 resource_note_versions
    published_version: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # 全文检索用列：标题 + 摘要 + 标签拼成的检索文本。
    # MySQL 8.0.16+ 的 InnoDB FULLTEXT 索引要求显式建索引（schema.sql 里的
    # `ft_search_text`），中文必须用 `WITH PARSER ngram`，默认 latin parser 无效。
    ft_search_text: Mapped[str | None] = mapped_column(Text, nullable=True)

    # 质量信号（设计书 §4.5 排序因子）。人工/教师标记优先于自动计算。
    quality_score: Mapped[float] = mapped_column(nullable=False, default=0.5)
    teacher_recommended: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    featured: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.now)

    # 扩展表关系
    note: Mapped["ResourceNote | None"] = relationship(
        back_populates="resource", cascade="all, delete-orphan", uselist=False
    )
    external: Mapped["ResourceExternal | None"] = relationship(
        back_populates="resource", cascade="all, delete-orphan", uselist=False
    )
    project_case: Mapped["ResourceProjectCase | None"] = relationship(
        back_populates="resource", cascade="all, delete-orphan", uselist=False
    )
    competition: Mapped["ResourceCompetition | None"] = relationship(
        back_populates="resource", cascade="all, delete-orphan", uselist=False
    )
    notice: Mapped["ResourceOfficialNotice | None"] = relationship(
        back_populates="resource", cascade="all, delete-orphan", uselist=False
    )
    tags: Mapped[list["ResourceTag"]] = relationship(
        back_populates="resource", cascade="all, delete-orphan", lazy="selectin"
    )


class ResourceNote(Base):
    """平台学习笔记。"""

    __tablename__ = "resource_notes"

    resource_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("resources.id", ondelete="CASCADE"), primary_key=True
    )
    body: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # 正文格式：plain（旧纯文本，按原样显示）/ markdown（长文编辑，安全渲染）
    content_format: Mapped[str] = mapped_column(String(16), nullable=False, default="plain")

    resource: Mapped["Resource"] = relationship(back_populates="note")


class ResourceNoteVersion(Base):
    """笔记版本记录（已发布版 / 工作稿分离，批次 3）。

    - 资源主表 + resource_notes 保留**当前可展示内容**（读者看到的版本）；
    - 本表保存每一版标题、摘要、正文、封面、可见范围、许可、来源与标签；
    - state：draft 工作稿 / submitted 已送审（冻结快照）/ returned 已退回 /
      rejected 已拒绝 / published 当前已发布 / superseded 已被新版取代 / withdrawn 已撤回；
    - (resource_id, version) 唯一。工作版本号与 resources.version 对应。
    """

    __tablename__ = "resource_note_versions"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    resource_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("resources.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    content_format: Mapped[str] = mapped_column(String(16), nullable=False, default="plain")
    cover_title: Mapped[str | None] = mapped_column(String(80), nullable=True)
    cover_template: Mapped[str | None] = mapped_column(String(32), nullable=True)
    cover_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    visibility: Mapped[str] = mapped_column(String(32), nullable=False, default="campus")
    license_code: Mapped[str] = mapped_column(
        String(32), nullable=False, default="all_rights_reserved"
    )
    source_note: Mapped[str | None] = mapped_column(String(255), nullable=True)
    tags: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    state: Mapped[str] = mapped_column(String(24), nullable=False, default="draft")
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=datetime.now, onupdate=datetime.now
    )
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    __table_args__ = (
        UniqueConstraint("resource_id", "version", name="uq_note_version"),
    )


class ResourceExternal(Base):
    """外部学习资源。"""

    __tablename__ = "resource_external_links"

    resource_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("resources.id", ondelete="CASCADE"), primary_key=True
    )
    url: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_platform: Mapped[str | None] = mapped_column(String(128), nullable=True)
    # link_status：active / broken / redirected / unknown
    link_status: Mapped[str] = mapped_column(String(32), nullable=False, default="unknown")

    resource: Mapped["Resource"] = relationship(back_populates="external")


class ResourceProjectCase(Base):
    """优秀案例 / 实践成果。"""

    __tablename__ = "resource_project_cases"

    resource_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("resources.id", ondelete="CASCADE"), primary_key=True
    )
    project_goal: Mapped[str | None] = mapped_column(Text, nullable=True)
    implementation_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    # authorization_state：pending / confirmed / partial / rejected
    authorization_state: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    team_members: Mapped[str | None] = mapped_column(Text, nullable=True)

    resource: Mapped["Resource"] = relationship(back_populates="project_case")


class ResourceCompetition(Base):
    """竞赛条目。"""

    __tablename__ = "resource_competitions"

    resource_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("resources.id", ondelete="CASCADE"), primary_key=True
    )
    organizer: Mapped[str | None] = mapped_column(String(255), nullable=True)
    official_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    registration_start: Mapped[date | None] = mapped_column(Date, nullable=True)
    registration_end: Mapped[date | None] = mapped_column(Date, nullable=True)
    # date_certainty：official_confirmed / estimated_from_previous_year /
    #                 user_submitted_unverified / unknown
    date_certainty: Mapped[str] = mapped_column(String(32), nullable=False, default="unknown")
    # 往届属性：current（当届）/ past（往届参考）/ unknown（待确认）
    edition_status: Mapped[str] = mapped_column(String(16), nullable=False, default="unknown")
    # 报名阶段：not_started / open / closed / ended / unknown
    registration_stage: Mapped[str] = mapped_column(String(16), nullable=False, default="unknown")
    categories: Mapped[str | None] = mapped_column(String(255), nullable=True)

    resource: Mapped["Resource"] = relationship(back_populates="competition")


class ResourceOfficialNotice(Base):
    """官方通知。"""

    __tablename__ = "resource_official_notices"

    resource_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("resources.id", ondelete="CASCADE"), primary_key=True
    )
    publisher_org: Mapped[str | None] = mapped_column(String(128), nullable=True)
    effective_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # importance：normal / high
    importance: Mapped[str] = mapped_column(String(16), nullable=False, default="normal")
    pinned: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    body: Mapped[str | None] = mapped_column(Text, nullable=True)

    resource: Mapped["Resource"] = relationship(back_populates="notice")


class ForumGroup(Base):
    """学习小组 / 论坛分组。"""

    __tablename__ = "forum_groups"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    creator_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    # join_policy：open / approve / course / invite（设计书 §6.2）
    join_policy: Mapped[str] = mapped_column(String(32), nullable=False, default="approve")
    visibility: Mapped[str] = mapped_column(String(32), nullable=False, default="campus")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="active")
    # 频道结构（§5.2.3）：JSON 数组 [{key,label,enabled,count}]
    channels: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    rules: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    member_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # 教师端补充字段（分组 / 目标 / 标签 / 图标）。
    # 早前这些只在前端的 teacher.js 里 —— 后端没有，
    # 于是教师端读到的永远是写死的示例数据。
    goal: Mapped[str | None] = mapped_column(Text, nullable=True)
    tags: Mapped[str | None] = mapped_column(Text, nullable=True)
    icon: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # 「面向哪些学生」的描述性文本 —— 不是可见范围词表。
    # visibility 是受控词表（private/campus/members/public），
    # 把这段描述塞进去会污染词表，所以单开一列。
    scope_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    # 「仅邀请」加入模式的邀请码。开放加入 / 需审批 / 按课程开放都用不到。
    invite_code: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # 暂停接收新的加入申请（存量申请仍可处理）；负责人交接/退出前的保护
    applications_paused: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=datetime.now, onupdate=datetime.now
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.now)


class ForumPost(Base):
    """论坛帖子 / 回复。"""

    __tablename__ = "forum_posts"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    group_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("forum_groups.id", ondelete="CASCADE"), nullable=True, index=True
    )
    parent_post_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    author_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False, default="")
    kind: Mapped[str | None] = mapped_column(String(32), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="published")
    # 内容版本号：回复/审核快照按版本核对
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    # 问题求助帖是否已解决（仅楼主或本组管理者可标记）
    resolved: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.now)


class ForumGroupMember(Base):
    """小组成员关系。

    ## 为什么必须有这张表

    在它之前，「小组成员」只是一个数字 —— `forum_groups.member_count`。
    没有成员关系，就没法回答这几个问题：

        - 这个人在不在这个小组里？（发帖要不要校验）
        - 谁是这个小组的管理者？（谁能改小组、谁能审批加入申请）
        - 这个小组都有谁？（成员列表）

    于是「加入小组」「申请加入」全都只能写浏览器内存。

    ## 与 forum_join_requests 的分工

    - `forum_group_members` —— **已加入**的成员（role: owner / co_manager / member）
    - `forum_join_requests` —— 加入**申请**（pending / approved / rejected）

    申请通过后才写进本表。一张表不分「申请中」和「已加入」，
    将来查「我的小组」时就得记得排除掉 pending 的那些 —— 容易漏。

    ## id 的取法

    `group_id:user_id` 组合成主键，天然防重复加入
    （同一对只能有一条 —— 想重复加入就退出再加入，删掉旧行即可）。
    """

    __tablename__ = "forum_group_members"

    id: Mapped[str] = mapped_column(String(96), primary_key=True)
    group_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("forum_groups.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    # owner（创建者）/ co_manager（共同管理员）/ member（普通成员）
    role: Mapped[str] = mapped_column(String(32), nullable=False, default="member")
    joined_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=datetime.now
    )

    __table_args__ = (
        UniqueConstraint("group_id", "user_id", name="uq_group_member"),
        Index("ix_members_user", "user_id"),
        Index("ix_members_group", "group_id"),
    )


class Category(Base):
    """内容分类。"""

    __tablename__ = "categories"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    parent_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    kind: Mapped[str] = mapped_column(String(32), nullable=False, default="resource")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="active")
    note: Mapped[str | None] = mapped_column(String(255), nullable=True)


class Tag(Base):
    """标签。canonical_tag_id 指向合并后的规范标签（设计书 §7.3）。"""

    __tablename__ = "tags"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    tag_group: Mapped[str] = mapped_column(String(32), nullable=False, default="tech")
    canonical_tag_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="active")
    __table_args__ = (UniqueConstraint("name", "tag_group", name="uq_tag_name_group"),)


class ResourceTag(Base):
    """资源 ↔ 标签 多对多。"""

    __tablename__ = "resource_tags"
    __table_args__ = (UniqueConstraint("resource_id", "tag_id", name="uq_resource_tag"),)

    resource_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("resources.id", ondelete="CASCADE"), primary_key=True
    )
    tag_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("tags.id", ondelete="CASCADE"), primary_key=True
    )

    resource: Mapped["Resource"] = relationship(back_populates="tags")
    tag: Mapped["Tag"] = relationship(lazy="selectin")


class ResourceFavorite(Base):
    """跨会话收藏关系；同一用户对同一资源最多一条。"""

    __tablename__ = "resource_favorites"
    __table_args__ = (Index("ix_resource_favorites_resource", "resource_id"),)

    user_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    resource_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("resources.id", ondelete="CASCADE"), primary_key=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.now)


class ReadingHistory(Base):
    """本人最近阅读记录（批次 5 · 续读）。

    仅本人可见；按账号 + 资源保存最近一次打开版本、段落位置与时间。
    资源撤权/撤回后接口不再返回受限标题。清除历史不影响收藏与任务。
    """

    __tablename__ = "reading_history"
    __table_args__ = (Index("ix_reading_history_user_time", "user_id", "updated_at"),)

    user_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    resource_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("resources.id", ondelete="CASCADE"), primary_key=True
    )
    version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    paragraph: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    progress: Mapped[float] = mapped_column(nullable=False, default=0)
    opened_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=datetime.now, onupdate=datetime.now
    )
