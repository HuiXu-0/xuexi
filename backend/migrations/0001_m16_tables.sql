-- 0001 · M16 的四张表（站内通知 / 账号恢复 / 教师资格确认 / 隐私设置）
--
-- 这些表此前只在 schema.sql 和 ensure_columns 里；现在纳入迁移机制，
-- 已有库执行 `python scripts/migrate.py up` 就能补齐（全部 IF NOT EXISTS，幂等）。

CREATE TABLE IF NOT EXISTS notifications (
  id           VARCHAR(64)  NOT NULL,
  user_id      VARCHAR(64)  NOT NULL,
  kind         VARCHAR(32)  NOT NULL,
  title        VARCHAR(255) NOT NULL,
  body         TEXT         NOT NULL,
  link         VARCHAR(255) NOT NULL DEFAULT '',
  ref_type     VARCHAR(32)  NOT NULL DEFAULT '',
  ref_id       VARCHAR(64)  NOT NULL DEFAULT '',
  dedupe_key   VARCHAR(160) NULL,
  read_at      DATETIME     NULL,
  created_at   DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uq_notification_dedupe (user_id, dedupe_key),
  KEY ix_notifications_user_created (user_id, created_at),
  CONSTRAINT fk_notifications_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS password_reset_requests (
  id              VARCHAR(64)  NOT NULL,
  user_id         VARCHAR(64)  NOT NULL,
  status          VARCHAR(16)  NOT NULL DEFAULT 'pending',
  note            TEXT         NOT NULL,
  code_hash       VARCHAR(255) NULL,
  code_expires_at DATETIME     NULL,
  requested_at    DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  reviewed_by     VARCHAR(64)  NULL,
  reviewed_at     DATETIME     NULL,
  used_at         DATETIME     NULL,
  PRIMARY KEY (id),
  KEY ix_password_reset_user_status (user_id, status),
  CONSTRAINT fk_password_reset_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS teacher_confirmations (
  id           VARCHAR(64)  NOT NULL,
  user_id      VARCHAR(64)  NOT NULL,
  status       VARCHAR(16)  NOT NULL DEFAULT 'pending',
  teacher_no   VARCHAR(64)  NOT NULL DEFAULT '',
  department   VARCHAR(128) NOT NULL DEFAULT '',
  note         TEXT         NOT NULL,
  review_note  TEXT         NOT NULL,
  reviewed_by  VARCHAR(64)  NULL,
  reviewed_at  DATETIME     NULL,
  created_at   DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY ix_teacher_confirmations_user_status (user_id, status),
  CONSTRAINT fk_teacher_confirmations_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS user_privacy_settings (
  user_id              VARCHAR(64) NOT NULL,
  allow_teacher_remind TINYINT(1)  NOT NULL DEFAULT 1,
  show_in_member_list  TINYINT(1)  NOT NULL DEFAULT 1,
  allow_case_recommend TINYINT(1)  NOT NULL DEFAULT 1,
  updated_at           DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (user_id),
  CONSTRAINT fk_user_privacy_settings_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
