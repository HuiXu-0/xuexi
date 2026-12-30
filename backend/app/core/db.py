"""数据库连接与会话管理。

用 SQLAlchemy 2.0 的声明式风格。

MySQL 注意事项：
- 引擎必须显式指定 charset=utf8mb4，否则中文/emoji 写入会报错；
- pool_pre_ping 用来避免 MySQL 8h 空闲断连（wait_timeout 默认 28800 秒）；
- 关系表的多对多关联用 secondary，映射到设计书 §2.7 的节点/边表。
"""

from __future__ import annotations

from collections.abc import Generator

from sqlalchemy import create_engine, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import get_settings


class Base(DeclarativeBase):
    """所有 ORM 模型的基类。"""


# ══════════════════════════════════════════════════════════════
# 补列
# ══════════════════════════════════════════════════════════════
# **为什么需要这里**
#
# `schema.sql` 用的是 `CREATE TABLE IF NOT EXISTS` ——
# 它对**已存在的表不会补列**。于是新加的字段在「新建的库」里没问题
# （CI 的测试库就是新建的），在「跑了很久的开发库」里却根本不存在，
# 报 Unknown column。
#
# 这个坑踩过两次：
#   - forum_groups 的 goal / tags / icon / scope_text（M6 加的）
#   - forum_groups 的 invite_code（M7 加的，建小组直接 500）
#
# 所以规矩是：**凡是在已有表上加列，都必须在这里登记一行**，
# 应用启动时自动补齐，种子脚本也调同一个函数 —— 两处清单不会跑偏。
COLUMN_ADDITIONS: list[tuple[str, str, str]] = [
    ("forum_groups", "goal", "TEXT NULL"),
    ("forum_groups", "tags", "TEXT NULL"),
    ("forum_groups", "icon", "VARCHAR(64) NULL"),
    ("forum_groups", "scope_text", "TEXT NULL"),
    ("forum_groups", "invite_code", "VARCHAR(32) NULL"),
    ("forum_groups", "applications_paused", "TINYINT(1) NOT NULL DEFAULT 0"),
    (
        "forum_groups",
        "updated_at",
        "DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP",
    ),
    ("reports", "reviewed_by", "VARCHAR(64) NULL"),
    ("reports", "reviewed_at", "DATETIME NULL"),
    ("reports", "resolution_note", "TEXT NULL"),
    ("appeals", "reviewed_by", "VARCHAR(64) NULL"),
    ("appeals", "reviewed_at", "DATETIME NULL"),
    ("appeals", "resolution_note", "TEXT NULL"),
    ("resource_case_authorizations", "requested_by", "VARCHAR(64) NULL"),
    ("teacher_notices", "group_id", "VARCHAR(64) NULL"),
    ("users", "password_changed_at", "DATETIME NULL"),
    ("resources", "cover_title", "VARCHAR(80) NULL"),
    ("resources", "cover_template", "VARCHAR(32) NULL"),
    ("resources", "cover_url", "VARCHAR(500) NULL"),
    ("resources", "published_version", "INT NULL"),
    ("resource_notes", "content_format", "VARCHAR(16) NOT NULL DEFAULT 'plain'"),
    ("resource_note_versions", "content_format", "VARCHAR(16) NOT NULL DEFAULT 'plain'"),
    ("resource_competitions", "edition_status", "VARCHAR(16) NOT NULL DEFAULT 'unknown'"),
    ("resource_competitions", "registration_stage", "VARCHAR(16) NOT NULL DEFAULT 'unknown'"),
    ("forum_posts", "version", "INT NOT NULL DEFAULT 1"),
    ("forum_posts", "resolved", "TINYINT(1) NOT NULL DEFAULT 0"),
    ("learning_goals", "duration_weeks", "INT NULL"),
]


def ensure_columns(db: Session) -> list[str]:
    """幂等地补齐新增列，返回实际补上的列（`表.列` 形式）。

    MySQL 不支持 `ALTER TABLE ... ADD COLUMN IF NOT EXISTS`，
    所以先查 information_schema 再决定要不要 ALTER。
    """
    added: list[str] = []
    # 新增独立收藏关系表采用幂等建表；旧开发库也能随应用启动升级。
    db.execute(
        text(
            "CREATE TABLE IF NOT EXISTS resource_favorites ("
            "user_id VARCHAR(64) NOT NULL, "
            "resource_id VARCHAR(64) NOT NULL, "
            "created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, "
            "PRIMARY KEY (user_id, resource_id), "
            "KEY ix_resource_favorites_resource (resource_id), "
            "CONSTRAINT fk_resource_favorites_user FOREIGN KEY (user_id) "
            "REFERENCES users(id) ON DELETE CASCADE, "
            "CONSTRAINT fk_resource_favorites_resource FOREIGN KEY (resource_id) "
            "REFERENCES resources(id) ON DELETE CASCADE"
            ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4"
        )
    )
    # 站内通知表（M16）：旧库同样随应用启动自动补建。
    db.execute(
        text(
            "CREATE TABLE IF NOT EXISTS notifications ("
            "id VARCHAR(64) NOT NULL, "
            "user_id VARCHAR(64) NOT NULL, "
            "kind VARCHAR(32) NOT NULL, "
            "title VARCHAR(255) NOT NULL, "
            "body TEXT NOT NULL, "
            "link VARCHAR(255) NOT NULL DEFAULT '', "
            "ref_type VARCHAR(32) NOT NULL DEFAULT '', "
            "ref_id VARCHAR(64) NOT NULL DEFAULT '', "
            "dedupe_key VARCHAR(160) NULL, "
            "read_at DATETIME NULL, "
            "created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, "
            "PRIMARY KEY (id), "
            "UNIQUE KEY uq_notification_dedupe (user_id, dedupe_key), "
            "KEY ix_notifications_user_created (user_id, created_at), "
            "CONSTRAINT fk_notifications_user FOREIGN KEY (user_id) "
            "REFERENCES users(id) ON DELETE CASCADE"
            ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4"
        )
    )
    # 笔记版本表（已发布版/工作稿分离）：旧库启动自动补建
    db.execute(
        text(
            "CREATE TABLE IF NOT EXISTS resource_note_versions ("
            "id VARCHAR(128) NOT NULL, "
            "resource_id VARCHAR(64) NOT NULL, "
            "version INT NOT NULL, "
            "title VARCHAR(255) NOT NULL, "
            "summary TEXT NULL, "
            "body TEXT NOT NULL, "
            "cover_title VARCHAR(80) NULL, "
            "cover_template VARCHAR(32) NULL, "
            "cover_url VARCHAR(500) NULL, "
            "visibility VARCHAR(32) NOT NULL DEFAULT 'campus', "
            "license_code VARCHAR(32) NOT NULL DEFAULT 'all_rights_reserved', "
            "source_note VARCHAR(255) NULL, "
            "tags TEXT NOT NULL, "
            "state VARCHAR(24) NOT NULL DEFAULT 'draft', "
            "created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, "
            "updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP, "
            "submitted_at DATETIME NULL, "
            "published_at DATETIME NULL, "
            "PRIMARY KEY (id), "
            "UNIQUE KEY uq_note_version (resource_id, version), "
            "CONSTRAINT fk_note_versions_resource FOREIGN KEY (resource_id) "
            "REFERENCES resources(id) ON DELETE CASCADE"
            ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4"
        )
    )
    # 邮箱验证码表：旧库同样随应用启动自动补建
    db.execute(
        text(
            "CREATE TABLE IF NOT EXISTS email_verification_codes ("
            "id VARCHAR(64) NOT NULL, "
            "email VARCHAR(255) NOT NULL, "
            "purpose VARCHAR(32) NOT NULL DEFAULT 'register', "
            "code_hash VARCHAR(128) NOT NULL, "
            "salt VARCHAR(64) NOT NULL, "
            "expires_at DATETIME NOT NULL, "
            "consumed_at DATETIME NULL, "
            "attempts INT NOT NULL DEFAULT 0, "
            "request_ip VARCHAR(64) NOT NULL DEFAULT '', "
            "created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, "
            "PRIMARY KEY (id), "
            "KEY ix_email_codes_lookup (email, purpose, created_at)"
            ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4"
        )
    )
    # Agent 提示词版本表：旧库同样随启动自动补建
    db.execute(
        text(
            "CREATE TABLE IF NOT EXISTS agent_prompt_versions ("
            "id VARCHAR(64) NOT NULL, "
            "agent_key VARCHAR(32) NOT NULL, "
            "version INT NOT NULL, "
            "system_prompt TEXT NOT NULL, "
            "change_reason VARCHAR(500) NOT NULL DEFAULT '', "
            "created_by VARCHAR(64) NULL, "
            "created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, "
            "PRIMARY KEY (id), "
            "UNIQUE KEY uq_agent_prompt_version (agent_key, version), "
            "KEY ix_agent_prompt_agent_created (agent_key, created_at)"
            ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4"
        )
    )
    # 账号恢复 / 教师资格确认 / 隐私设置（M16）：旧库同样随启动自动补建。
    for ddl in (
        "CREATE TABLE IF NOT EXISTS password_reset_requests ("
        "id VARCHAR(64) NOT NULL, "
        "user_id VARCHAR(64) NOT NULL, "
        "status VARCHAR(16) NOT NULL DEFAULT 'pending', "
        "note TEXT NOT NULL, "
        "code_hash VARCHAR(255) NULL, "
        "code_expires_at DATETIME NULL, "
        "requested_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, "
        "reviewed_by VARCHAR(64) NULL, "
        "reviewed_at DATETIME NULL, "
        "used_at DATETIME NULL, "
        "PRIMARY KEY (id), "
        "KEY ix_password_reset_user_status (user_id, status), "
        "CONSTRAINT fk_password_reset_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE"
        ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4",
        "CREATE TABLE IF NOT EXISTS teacher_confirmations ("
        "id VARCHAR(64) NOT NULL, "
        "user_id VARCHAR(64) NOT NULL, "
        "status VARCHAR(16) NOT NULL DEFAULT 'pending', "
        "teacher_no VARCHAR(64) NOT NULL DEFAULT '', "
        "department VARCHAR(128) NOT NULL DEFAULT '', "
        "note TEXT NOT NULL, "
        "review_note TEXT NOT NULL, "
        "reviewed_by VARCHAR(64) NULL, "
        "reviewed_at DATETIME NULL, "
        "created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, "
        "PRIMARY KEY (id), "
        "KEY ix_teacher_confirmations_user_status (user_id, status), "
        "CONSTRAINT fk_teacher_confirmations_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE"
        ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4",
        "CREATE TABLE IF NOT EXISTS user_privacy_settings ("
        "user_id VARCHAR(64) NOT NULL, "
        "allow_teacher_remind TINYINT(1) NOT NULL DEFAULT 1, "
        "show_in_member_list TINYINT(1) NOT NULL DEFAULT 1, "
        "allow_case_recommend TINYINT(1) NOT NULL DEFAULT 1, "
        "updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, "
        "PRIMARY KEY (user_id), "
        "CONSTRAINT fk_user_privacy_settings_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE"
        ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4",
        # 协议版本记录（R05）：注册时同意的协议版本，改版后保留历史
        "CREATE TABLE IF NOT EXISTS user_agreements ("
        "id VARCHAR(64) NOT NULL, "
        "user_id VARCHAR(64) NOT NULL, "
        "version VARCHAR(32) NOT NULL, "
        "agreed_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, "
        "PRIMARY KEY (id), "
        "UNIQUE KEY uq_user_agreement_version (user_id, version), "
        "CONSTRAINT fk_user_agreements_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE"
        ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4",
        # 本人最近阅读记录（批次 5 · 续读）：旧库随启动自动补建
        "CREATE TABLE IF NOT EXISTS reading_history ("
        "user_id VARCHAR(64) NOT NULL, "
        "resource_id VARCHAR(64) NOT NULL, "
        "version INT NULL, "
        "paragraph INT NOT NULL DEFAULT 0, "
        "progress DOUBLE NOT NULL DEFAULT 0, "
        "opened_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, "
        "updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP, "
        "PRIMARY KEY (user_id, resource_id), "
        "KEY ix_reading_history_user_time (user_id, updated_at), "
        "CONSTRAINT fk_reading_history_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE, "
        "CONSTRAINT fk_reading_history_resource FOREIGN KEY (resource_id) REFERENCES resources(id) ON DELETE CASCADE"
        ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4",
        # 学习计划确认幂等记录（批次 5）
        "CREATE TABLE IF NOT EXISTS learning_plan_confirm_requests ("
        "request_id VARCHAR(64) NOT NULL, "
        "user_id VARCHAR(64) NOT NULL, "
        "plan_id VARCHAR(64) NOT NULL, "
        "created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, "
        "PRIMARY KEY (request_id), "
        "KEY ix_plan_confirm_user (user_id), "
        "CONSTRAINT fk_plan_confirm_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE, "
        "CONSTRAINT fk_plan_confirm_plan FOREIGN KEY (plan_id) REFERENCES learning_plans(id) ON DELETE CASCADE"
        ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4",
    ):
        db.execute(text(ddl))

    for table, column, ddl in COLUMN_ADDITIONS:
        found = db.execute(
            text(
                "SELECT COUNT(*) FROM information_schema.columns "
                "WHERE table_schema = DATABASE() AND table_name = :t AND column_name = :c"
            ),
            {"t": table, "c": column},
        ).scalar_one()
        if not found:
            db.execute(text(f"ALTER TABLE `{table}` ADD COLUMN `{column}` {ddl}"))
            added.append(f"{table}.{column}")
    if added:
        db.commit()
    has_notice_group_index = db.execute(
        text(
            "SELECT COUNT(*) FROM information_schema.statistics "
            "WHERE table_schema = DATABASE() AND table_name = 'teacher_notices' "
            "AND index_name = 'ix_teacher_notices_group'"
        )
    ).scalar_one()
    if not has_notice_group_index:
        db.execute(text("CREATE INDEX ix_teacher_notices_group ON teacher_notices(group_id)"))
        db.commit()
    return added


_settings = get_settings()

engine = create_engine(
    _settings.database_url,
    pool_pre_ping=True,
    pool_recycle=3600,
    pool_size=10,
    max_overflow=20,
    echo=False,
    future=True,
)

SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)


def get_db() -> Generator[Session, None, None]:
    """FastAPI 依赖：每个请求一个会话。"""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
