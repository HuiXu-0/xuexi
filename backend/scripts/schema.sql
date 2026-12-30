-- =============================================================================
-- 校园学习资源共享与知识协作平台 · 数据库结构
-- MySQL 8.x
--
-- 对应《校园学习资源共享平台_三大Agent可执行设计与领域本体_V1.0》
--   §2 统一领域本体　§7 数据库逻辑模型
--
-- 与设计书的差异（MySQL vs PostgreSQL）：
--   1. 向量检索：PostgreSQL 用 pgvector；MySQL 8 无原生向量类型，
--      本方案把 embedding 存 JSON，应用层算余弦相似度。
--      当前数据量（几十条）完全够用；上万条后应换专用向量库。
--   2. 全文检索：MySQL 用 InnoDB FULLTEXT + **ngram 解析器**（中文必需，
--      默认 latin parser 对中文无效）。
--
-- 执行：mysql -u root -p < schema.sql
-- =============================================================================

CREATE DATABASE IF NOT EXISTS campus_platform
  DEFAULT CHARACTER SET utf8mb4
  DEFAULT COLLATE utf8mb4_unicode_ci;

USE campus_platform;

-- ── 用户 / 角色 / 权限 / 能力位 ──────────────────────────────

CREATE TABLE IF NOT EXISTS users (
  id              VARCHAR(64)   NOT NULL,
  display_name    VARCHAR(128)  NOT NULL,
  email           VARCHAR(255)  NULL,
  password_hash   VARCHAR(255)  NOT NULL,
  status          VARCHAR(32)   NOT NULL DEFAULT 'active',
  violations      INT           NOT NULL DEFAULT 0,
  restriction     VARCHAR(32)   NULL,
  password_changed_at DATETIME  NULL,
  created_at      DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at      DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uq_users_email (email),
  KEY ix_users_status (status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS roles (
  id          VARCHAR(64)  NOT NULL,
  code        VARCHAR(64)  NOT NULL,
  name        VARCHAR(64)  NOT NULL,
  description VARCHAR(255) NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uq_roles_code (code)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS permissions (
  id          VARCHAR(64)  NOT NULL,
  code        VARCHAR(128) NOT NULL,
  scope       VARCHAR(64)  NULL,
  description VARCHAR(255) NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uq_permissions_code (code)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS user_roles (
  user_id    VARCHAR(64)  NOT NULL,
  role_id    VARCHAR(64)  NOT NULL,
  granted_by VARCHAR(64)  NULL,
  granted_at DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (user_id, role_id),
  KEY ix_user_roles_role (role_id),
  CONSTRAINT fk_user_roles_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
  CONSTRAINT fk_user_roles_role FOREIGN KEY (role_id) REFERENCES roles(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS role_permissions (
  role_id       VARCHAR(64) NOT NULL,
  permission_id VARCHAR(64) NOT NULL,
  PRIMARY KEY (role_id, permission_id),
  KEY ix_role_permissions_perm (permission_id),
  CONSTRAINT fk_role_permissions_role FOREIGN KEY (role_id) REFERENCES roles(id) ON DELETE CASCADE,
  CONSTRAINT fk_role_permissions_perm FOREIGN KEY (permission_id) REFERENCES permissions(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 授权范围（§12 能力位 scope_grant）
CREATE TABLE IF NOT EXISTS scope_grants (
  id             VARCHAR(64)  NOT NULL,
  label          VARCHAR(128) NOT NULL,
  resource_types TEXT         NOT NULL,
  subject_ids    TEXT         NOT NULL,
  group_ids      TEXT         NOT NULL,
  note           TEXT         NULL,
  created_at     DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 能力位：group_owner / content_admin / reviewer
CREATE TABLE IF NOT EXISTS user_capabilities (
  id             VARCHAR(64) NOT NULL,
  user_id        VARCHAR(64) NOT NULL,
  code           VARCHAR(64) NOT NULL,
  scope_grant_id VARCHAR(64) NULL,
  granted_by     VARCHAR(64) NULL,
  granted_at     DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  revoked_at     DATETIME    NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uq_user_capability (user_id, code),
  KEY ix_user_capabilities_user (user_id),
  CONSTRAINT fk_user_capabilities_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
  CONSTRAINT fk_user_capabilities_scope FOREIGN KEY (scope_grant_id) REFERENCES scope_grants(id) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ── 资源主表 + 扩展表 ───────────────────────────────────────

CREATE TABLE IF NOT EXISTS resources (
  id                 VARCHAR(64)   NOT NULL,
  resource_type      VARCHAR(32)   NOT NULL,
  title              VARCHAR(255)  NOT NULL,
  summary            TEXT          NULL,
  cover_title        VARCHAR(80)   NULL,
  cover_template     VARCHAR(32)   NULL,
  cover_url          VARCHAR(500)  NULL,
  author_id          VARCHAR(64)   NULL,
  created_by         VARCHAR(64)   NULL,
  status             VARCHAR(32)   NOT NULL DEFAULT 'draft',
  visibility         VARCHAR(32)   NOT NULL DEFAULT 'campus',
  license_code       VARCHAR(32)   NOT NULL DEFAULT 'all_rights_reserved',
  category_id        VARCHAR(64)   NULL,
  difficulty         VARCHAR(32)   NULL,
  language           VARCHAR(16)   NULL,
  published_at       DATETIME      NULL,
  updated_at         DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  last_verified_at   DATETIME      NULL,
  source_type        VARCHAR(32)   NOT NULL DEFAULT 'student',
  source_url         TEXT          NULL,
  source_note        VARCHAR(255)  NULL,
  content_hash       VARCHAR(64)   NULL,
  version            INT           NOT NULL DEFAULT 1,
  published_version  INT           NULL,
  quality_score      DOUBLE        NOT NULL DEFAULT 0.5,
  teacher_recommended TINYINT(1)   NOT NULL DEFAULT 0,
  featured           TINYINT(1)   NOT NULL DEFAULT 0,
  created_at         DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP,
  ft_search_text     TEXT          NULL,
  PRIMARY KEY (id),
  KEY ix_resources_type_status (resource_type, status),
  KEY ix_resources_visibility (visibility),
  KEY ix_resources_author (author_id),
  KEY ix_resources_updated (updated_at),
  CONSTRAINT fk_resources_author FOREIGN KEY (author_id) REFERENCES users(id) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 中文全文索引：ngram 解析器（MySQL 8.0.16+ 的 InnoDB FULLTEXT 必需）
-- 用动态 SQL 包一层，保证脚本**可重复执行**：
-- 索引已存在时跳过，否则 ADD FULLTEXT 会报 1061 并中断后面的建表。
SET @ft_sql = (
  SELECT IF(
    (SELECT COUNT(*) FROM information_schema.STATISTICS
      WHERE table_schema = DATABASE()
        AND table_name = 'resources'
        AND index_name = 'ft_search_text') > 0,
    'DO 0',
    'ALTER TABLE resources
       ADD FULLTEXT KEY ft_search_text (ft_search_text) WITH PARSER ngram'
  )
);
PREPARE ft_stmt FROM @ft_sql;
EXECUTE ft_stmt;
DEALLOCATE PREPARE ft_stmt;

CREATE TABLE IF NOT EXISTS resource_notes (
  resource_id    VARCHAR(64) NOT NULL,
  body           TEXT        NOT NULL,
  content_format VARCHAR(16) NOT NULL DEFAULT 'plain',
  PRIMARY KEY (resource_id),
  CONSTRAINT fk_resource_notes_resource FOREIGN KEY (resource_id) REFERENCES resources(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 笔记版本（已发布版 / 工作稿分离）：资源主表保留当前可展示内容，工作稿单独存
CREATE TABLE IF NOT EXISTS resource_note_versions (
  id             VARCHAR(128) NOT NULL,
  resource_id    VARCHAR(64)  NOT NULL,
  version        INT          NOT NULL,
  title          VARCHAR(255) NOT NULL,
  summary        TEXT         NULL,
  body           TEXT         NOT NULL,
  content_format VARCHAR(16)  NOT NULL DEFAULT 'plain',
  cover_title    VARCHAR(80)  NULL,
  cover_template VARCHAR(32)  NULL,
  cover_url      VARCHAR(500) NULL,
  visibility     VARCHAR(32)  NOT NULL DEFAULT 'campus',
  license_code   VARCHAR(32)  NOT NULL DEFAULT 'all_rights_reserved',
  source_note    VARCHAR(255) NULL,
  tags           TEXT         NOT NULL,
  state          VARCHAR(24)  NOT NULL DEFAULT 'draft',
  created_at     DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at     DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  submitted_at   DATETIME     NULL,
  published_at   DATETIME     NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uq_note_version (resource_id, version),
  CONSTRAINT fk_note_versions_resource FOREIGN KEY (resource_id) REFERENCES resources(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS resource_external_links (
  resource_id     VARCHAR(64) NOT NULL,
  url             TEXT        NULL,
  source_platform VARCHAR(128) NULL,
  link_status     VARCHAR(32) NOT NULL DEFAULT 'unknown',
  PRIMARY KEY (resource_id),
  CONSTRAINT fk_resource_external_resource FOREIGN KEY (resource_id) REFERENCES resources(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS resource_project_cases (
  resource_id         VARCHAR(64) NOT NULL,
  project_goal        TEXT        NULL,
  implementation_summary TEXT     NULL,
  authorization_state VARCHAR(32) NOT NULL DEFAULT 'pending',
  team_members        TEXT        NULL,
  PRIMARY KEY (resource_id),
  CONSTRAINT fk_resource_cases_resource FOREIGN KEY (resource_id) REFERENCES resources(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS resource_competitions (
  resource_id        VARCHAR(64) NOT NULL,
  organizer          VARCHAR(255) NULL,
  official_url       TEXT        NULL,
  registration_start DATE        NULL,
  registration_end   DATE        NULL,
  date_certainty     VARCHAR(32) NOT NULL DEFAULT 'unknown',
  edition_status     VARCHAR(16) NOT NULL DEFAULT 'unknown',
  registration_stage VARCHAR(16) NOT NULL DEFAULT 'unknown',
  categories         VARCHAR(255) NULL,
  PRIMARY KEY (resource_id),
  CONSTRAINT fk_resource_competitions_resource FOREIGN KEY (resource_id) REFERENCES resources(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS resource_official_notices (
  resource_id   VARCHAR(64) NOT NULL,
  publisher_org VARCHAR(128) NULL,
  effective_at  DATETIME    NULL,
  expires_at    DATETIME    NULL,
  importance    VARCHAR(16) NOT NULL DEFAULT 'normal',
  pinned        TINYINT(1)  NOT NULL DEFAULT 0,
  body          TEXT        NULL,
  PRIMARY KEY (resource_id),
  CONSTRAINT fk_resource_notices_resource FOREIGN KEY (resource_id) REFERENCES resources(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS forum_groups (
  id           VARCHAR(64)  NOT NULL,
  name         VARCHAR(255) NOT NULL,
  description  TEXT         NULL,
  creator_id   VARCHAR(64)  NULL,
  join_policy  VARCHAR(32)  NOT NULL DEFAULT 'approve',
  visibility   VARCHAR(32)  NOT NULL DEFAULT 'campus',
  status       VARCHAR(32)  NOT NULL DEFAULT 'active',
  channels     TEXT         NOT NULL,
  rules        TEXT         NOT NULL,
  member_count INT          NOT NULL DEFAULT 0,
  goal         TEXT         NULL,
  tags         TEXT         NULL,
  icon         VARCHAR(64)  NULL,
  scope_text   TEXT         NULL,
  invite_code VARCHAR(32)  NULL,
  applications_paused TINYINT(1) NOT NULL DEFAULT 0,
  updated_at   DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  created_at   DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY ix_forum_groups_creator (creator_id),
  CONSTRAINT fk_forum_groups_creator FOREIGN KEY (creator_id) REFERENCES users(id) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS forum_posts (
  id              VARCHAR(64)  NOT NULL,
  group_id        VARCHAR(64)  NULL,
  parent_post_id  VARCHAR(64)  NULL,
  author_id       VARCHAR(64)  NULL,
  title           VARCHAR(255) NOT NULL,
  body            TEXT         NOT NULL,
  kind            VARCHAR(32)  NULL,
  status          VARCHAR(32)  NOT NULL DEFAULT 'published',
  version         INT          NOT NULL DEFAULT 1,
  resolved        TINYINT(1)   NOT NULL DEFAULT 0,
  created_at      DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY ix_forum_posts_group (group_id),
  KEY ix_forum_posts_author (author_id),
  CONSTRAINT fk_forum_posts_group FOREIGN KEY (group_id) REFERENCES forum_groups(id) ON DELETE CASCADE,
  CONSTRAINT fk_forum_posts_author FOREIGN KEY (author_id) REFERENCES users(id) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 小组成员关系。
-- 在它之前「成员」只是一个数字（forum_groups.member_count），
-- 没有它就答不了「这个人在不在这个小组里」「谁是这个小组的管理者」。
--
-- 与 forum_join_requests 的分工：
--   本表 = 已加入的成员；forum_join_requests = 加入申请（申请通过后才写进本表）。
CREATE TABLE IF NOT EXISTS forum_group_members (
  id        VARCHAR(96) NOT NULL,
  group_id  VARCHAR(64) NOT NULL,
  user_id   VARCHAR(64) NOT NULL,
  role      VARCHAR(32) NOT NULL DEFAULT 'member',
  joined_at DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uq_group_member (group_id, user_id),
  KEY ix_members_user (user_id),
  KEY ix_members_group (group_id),
  CONSTRAINT fk_members_group FOREIGN KEY (group_id) REFERENCES forum_groups(id) ON DELETE CASCADE,
  CONSTRAINT fk_members_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS categories (
  id        VARCHAR(64)  NOT NULL,
  name      VARCHAR(128) NOT NULL,
  parent_id VARCHAR(64)  NULL,
  kind      VARCHAR(32)  NOT NULL DEFAULT 'resource',
  status    VARCHAR(32)  NOT NULL DEFAULT 'active',
  note      VARCHAR(255) NULL,
  PRIMARY KEY (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS tags (
  id               VARCHAR(64)  NOT NULL,
  name             VARCHAR(128) NOT NULL,
  tag_group        VARCHAR(32)  NOT NULL DEFAULT 'tech',
  canonical_tag_id VARCHAR(64)  NULL,
  status           VARCHAR(32)  NOT NULL DEFAULT 'active',
  PRIMARY KEY (id),
  UNIQUE KEY uq_tag_name_group (name, tag_group)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS resource_tags (
  resource_id VARCHAR(64) NOT NULL,
  tag_id      VARCHAR(64) NOT NULL,
  PRIMARY KEY (resource_id, tag_id),
  KEY ix_resource_tags_tag (tag_id),
  CONSTRAINT fk_resource_tags_resource FOREIGN KEY (resource_id) REFERENCES resources(id) ON DELETE CASCADE,
  CONSTRAINT fk_resource_tags_tag FOREIGN KEY (tag_id) REFERENCES tags(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS resource_favorites (
  user_id     VARCHAR(64) NOT NULL,
  resource_id VARCHAR(64) NOT NULL,
  created_at  DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (user_id, resource_id),
  KEY ix_resource_favorites_resource (resource_id),
  CONSTRAINT fk_resource_favorites_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
  CONSTRAINT fk_resource_favorites_resource FOREIGN KEY (resource_id) REFERENCES resources(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 向量分片（MySQL 无原生向量类型，embedding 存 JSON）
CREATE TABLE IF NOT EXISTS resource_embedding_chunks (
  id              VARCHAR(64) NOT NULL,
  resource_id     VARCHAR(64) NOT NULL,
  chunk_index     INT         NOT NULL DEFAULT 0,
  chunk_text      TEXT        NULL,
  embedding_json  MEDIUMTEXT  NULL,
  embedding_model VARCHAR(64) NULL,
  indexed_at      DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uq_embedding_chunk (resource_id, chunk_index),
  KEY ix_embedding_resource (resource_id),
  CONSTRAINT fk_embedding_resource FOREIGN KEY (resource_id) REFERENCES resources(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ── 教师端（学习小组 / 通知 / 提问 / 案例范围确认）────────────────
-- 这几张表对应的数据此前只存在于前端的静态文件里，
-- 教师端五个页面读的是写死的示例数据，服务器上并没有这些记录。

CREATE TABLE IF NOT EXISTS forum_join_requests (
  id             VARCHAR(64)  NOT NULL,
  group_id       VARCHAR(64)  NOT NULL,
  applicant_id   VARCHAR(64)  NULL,
  applicant_name VARCHAR(128) NULL,
  reason         TEXT         NULL,
  status         VARCHAR(32)  NOT NULL DEFAULT 'pending',
  handled_by     VARCHAR(64)  NULL,
  handled_at     DATETIME     NULL,
  created_at     DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY ix_join_requests_group (group_id),
  KEY ix_join_requests_status (status),
  CONSTRAINT fk_join_requests_group FOREIGN KEY (group_id) REFERENCES forum_groups(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS teacher_notices (
  id             VARCHAR(64)  NOT NULL,
  group_id       VARCHAR(64)  NULL,
  title          VARCHAR(255) NOT NULL,
  publisher      VARCHAR(128) NULL,
  publisher_unit VARCHAR(128) NULL,
  body           TEXT         NULL,
  importance     VARCHAR(32)  NOT NULL DEFAULT 'normal',
  visibility     VARCHAR(32)  NOT NULL DEFAULT 'campus',
  pinned         TINYINT(1)   NOT NULL DEFAULT 0,
  state          VARCHAR(32)  NOT NULL DEFAULT 'published',
  changes        TEXT         NULL,
  published_at   DATETIME     NULL,
  expires_at     DATETIME     NULL,
  created_at     DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY ix_teacher_notices_group (group_id),
  KEY ix_teacher_notices_state (state),
  CONSTRAINT fk_teacher_notices_group FOREIGN KEY (group_id) REFERENCES forum_groups(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS teacher_questions (
  id          VARCHAR(64)  NOT NULL,
  kind        VARCHAR(32)  NOT NULL DEFAULT 'ask',
  title       VARCHAR(255) NOT NULL,
  body        TEXT         NULL,
  asker_id    VARCHAR(64)  NULL,
  asker_name  VARCHAR(128) NULL,
  group_id    VARCHAR(64)  NULL,
  group_title VARCHAR(255) NULL,
  priority    VARCHAR(32)  NOT NULL DEFAULT 'normal',
  status      VARCHAR(32)  NOT NULL DEFAULT 'open',
  due_at      DATETIME     NULL,
  answered_at DATETIME     NULL,
  answer      TEXT         NULL,
  created_at  DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY ix_teacher_questions_status (status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 案例展示范围的确认记录（设计书 §6.3.3）。
-- 注意：**没有「代确认人」字段** —— 教师只能查看和提醒，
-- 不能替学生确认或扩大范围。
CREATE TABLE IF NOT EXISTS resource_case_authorizations (
  id           VARCHAR(64)  NOT NULL,
  case_id      VARCHAR(64)  NOT NULL,
  case_title   VARCHAR(255) NULL,
  requested_by VARCHAR(64)  NULL,
  student_id   VARCHAR(64)  NULL,
  sections     TEXT         NOT NULL,
  state        VARCHAR(32)  NOT NULL DEFAULT 'pending',
  note         TEXT         NULL,
  confirmed_at DATETIME     NULL,
  updated_at   DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY ix_case_auth_case (case_id),
  CONSTRAINT fk_case_auth_case FOREIGN KEY (case_id) REFERENCES resources(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ── 审核治理 ────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS moderation_rules (
  id         VARCHAR(64)  NOT NULL,
  name       VARCHAR(255) NOT NULL,
  rule_type  VARCHAR(32)  NOT NULL DEFAULT 'semantic',
  scope      VARCHAR(255) NOT NULL,
  severity   VARCHAR(16)  NOT NULL DEFAULT 'medium',
  enabled    TINYINT(1)   NOT NULL DEFAULT 1,
  body       TEXT         NOT NULL,
  created_at DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY ix_rules_enabled (enabled)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS moderation_rule_versions (
  id            VARCHAR(64) NOT NULL,
  rule_id       VARCHAR(64) NOT NULL,
  version       INT         NOT NULL,
  body          TEXT        NOT NULL,
  change_reason TEXT        NOT NULL,
  created_by    VARCHAR(64) NULL,
  created_at    DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  is_current    TINYINT(1)  NOT NULL DEFAULT 1,
  PRIMARY KEY (id),
  KEY ix_rule_version_rule (rule_id, version),
  CONSTRAINT fk_rule_versions_rule FOREIGN KEY (rule_id) REFERENCES moderation_rules(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS moderation_cases (
  id                    VARCHAR(64) NOT NULL,
  content_type          VARCHAR(32) NOT NULL,
  content_id            VARCHAR(64) NOT NULL,
  content_version       INT        NOT NULL DEFAULT 1,
  content_hash          VARCHAR(64) NULL,
  snapshot              TEXT       NOT NULL,
  submitter_id          VARCHAR(64) NULL,
  status                VARCHAR(32) NOT NULL DEFAULT 'created',
  assigned_reviewer_id  VARCHAR(64) NULL,
  scope_grant_id        VARCHAR(64) NULL,
  created_at            DATETIME   NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at            DATETIME   NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY ix_case_status (status),
  KEY ix_case_target (content_type, content_id),
  KEY ix_case_reviewer (assigned_reviewer_id),
  CONSTRAINT fk_cases_submitter FOREIGN KEY (submitter_id) REFERENCES users(id) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS moderation_decisions (
  id                  VARCHAR(64) NOT NULL,
  case_id             VARCHAR(64) NOT NULL,
  decision            VARCHAR(16) NOT NULL,
  risk_categories     TEXT        NOT NULL,
  risk_level          VARCHAR(16) NOT NULL DEFAULT 'low',
  evidence            TEXT        NOT NULL,
  uncertainty_reasons TEXT        NOT NULL,
  rule_hits           TEXT        NOT NULL,
  reasoning           TEXT        NULL,
  rule_version        VARCHAR(64) NULL,
  model_version       VARCHAR(64) NULL,
  prompt_version      VARCHAR(64) NULL,
  confidence          DOUBLE      NULL,
  produced_by         VARCHAR(32) NOT NULL DEFAULT 'agent',
  created_at          DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY ix_decisions_case (case_id),
  CONSTRAINT fk_decisions_case FOREIGN KEY (case_id) REFERENCES moderation_cases(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS moderation_reviews (
  id             VARCHAR(64) NOT NULL,
  case_id        VARCHAR(64) NOT NULL,
  reviewer_id    VARCHAR(64) NULL,
  reviewer_type  VARCHAR(16) NOT NULL DEFAULT 'admin',
  action         VARCHAR(32) NOT NULL,
  reason         TEXT        NOT NULL,
  overrode_agent TINYINT(1)  NOT NULL DEFAULT 0,
  created_at     DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY ix_reviews_case (case_id),
  CONSTRAINT fk_reviews_case FOREIGN KEY (case_id) REFERENCES moderation_cases(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS reports (
  id          VARCHAR(64) NOT NULL,
  reporter_id VARCHAR(64) NULL,
  target_type VARCHAR(32) NOT NULL,
  target_id   VARCHAR(64) NOT NULL,
  reason      TEXT        NOT NULL,
  status      VARCHAR(32) NOT NULL DEFAULT 'submitted',
  reviewed_by VARCHAR(64) NULL,
  reviewed_at DATETIME    NULL,
  resolution_note TEXT    NULL,
  created_at  DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY ix_reports_target (target_type, target_id),
  CONSTRAINT fk_reports_reporter FOREIGN KEY (reporter_id) REFERENCES users(id) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS appeals (
  id           VARCHAR(64) NOT NULL,
  case_id      VARCHAR(64) NOT NULL,
  appellant_id VARCHAR(64) NULL,
  reason       TEXT        NOT NULL,
  status       VARCHAR(32) NOT NULL DEFAULT 'submitted',
  reviewed_by  VARCHAR(64) NULL,
  reviewed_at  DATETIME    NULL,
  resolution_note TEXT     NULL,
  created_at   DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY ix_appeals_case (case_id),
  CONSTRAINT fk_appeals_case FOREIGN KEY (case_id) REFERENCES moderation_cases(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ── 知识本体 ────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS knowledge_domains (
  id          VARCHAR(64)  NOT NULL,
  name        VARCHAR(128) NOT NULL,
  description TEXT         NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uq_domains_name (name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS knowledge_concepts (
  id             VARCHAR(64)  NOT NULL,
  canonical_name VARCHAR(128) NOT NULL,
  description    TEXT         NULL,
  domain_id      VARCHAR(64)  NULL,
  difficulty     VARCHAR(32)  NOT NULL DEFAULT 'unknown',
  status         VARCHAR(32)  NOT NULL DEFAULT 'active',
  PRIMARY KEY (id),
  UNIQUE KEY uq_concepts_name (canonical_name),
  KEY ix_concepts_domain (domain_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS knowledge_relations (
  id               VARCHAR(64) NOT NULL,
  source_id        VARCHAR(64) NOT NULL,
  relation_type    VARCHAR(32) NOT NULL DEFAULT 'prerequisite_of',
  target_id        VARCHAR(64) NOT NULL,
  weight           DOUBLE      NULL,
  confidence_label VARCHAR(32) NOT NULL DEFAULT 'unknown',
  source_type      VARCHAR(32) NOT NULL DEFAULT 'teacher',
  source_ref_id    VARCHAR(64) NULL,
  version          INT         NOT NULL DEFAULT 1,
  created_at       DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uq_knowledge_relation (source_id, relation_type, target_id),
  KEY ix_kr_source (source_id, relation_type),
  KEY ix_kr_target (target_id, relation_type),
  CONSTRAINT fk_kr_source FOREIGN KEY (source_id) REFERENCES knowledge_concepts(id) ON DELETE CASCADE,
  CONSTRAINT fk_kr_target FOREIGN KEY (target_id) REFERENCES knowledge_concepts(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS skills (
  id                  VARCHAR(64)  NOT NULL,
  name                VARCHAR(128) NOT NULL,
  description         TEXT         NULL,
  assessment_method   VARCHAR(255) NULL,
  status              VARCHAR(32)  NOT NULL DEFAULT 'active',
  PRIMARY KEY (id),
  UNIQUE KEY uq_skills_name (name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS skill_concept_relations (
  id               VARCHAR(64) NOT NULL,
  skill_id         VARCHAR(64) NOT NULL,
  concept_id       VARCHAR(64) NOT NULL,
  confidence_label VARCHAR(32) NOT NULL DEFAULT 'unknown',
  source_type      VARCHAR(32) NOT NULL DEFAULT 'teacher',
  PRIMARY KEY (id),
  UNIQUE KEY uq_skill_concept (skill_id, concept_id),
  KEY ix_scr_concept (concept_id),
  CONSTRAINT fk_scr_skill FOREIGN KEY (skill_id) REFERENCES skills(id) ON DELETE CASCADE,
  CONSTRAINT fk_scr_concept FOREIGN KEY (concept_id) REFERENCES knowledge_concepts(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS resource_concepts (
  id               VARCHAR(64) NOT NULL,
  resource_id      VARCHAR(64) NOT NULL,
  concept_id       VARCHAR(64) NOT NULL,
  relation_type    VARCHAR(32) NOT NULL DEFAULT 'about',
  confidence_label VARCHAR(32) NOT NULL DEFAULT 'unknown',
  source_type      VARCHAR(32) NOT NULL DEFAULT 'teacher',
  PRIMARY KEY (id),
  UNIQUE KEY uq_res_concept (resource_id, concept_id, relation_type),
  KEY ix_res_concepts_concept (concept_id),
  CONSTRAINT fk_res_concepts_resource FOREIGN KEY (resource_id) REFERENCES resources(id) ON DELETE CASCADE,
  CONSTRAINT fk_res_concepts_concept FOREIGN KEY (concept_id) REFERENCES knowledge_concepts(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS ontology_change_requests (
  id            VARCHAR(64) NOT NULL,
  relation_type VARCHAR(32) NOT NULL,
  source_id     VARCHAR(64) NOT NULL,
  target_id     VARCHAR(64) NOT NULL,
  reason        TEXT        NOT NULL,
  source_type   VARCHAR(32) NOT NULL DEFAULT 'agent_suggestion',
  status        VARCHAR(32) NOT NULL DEFAULT 'proposed',
  reviewed_by   VARCHAR(64) NULL,
  created_at    DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY ix_ocr_status (status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ── 学习过程 ────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS learning_profiles (
  user_id         VARCHAR(64) NOT NULL,
  profile_version INT         NOT NULL DEFAULT 1,
  basics          TEXT        NOT NULL,
  preferences     TEXT        NOT NULL,
  updated_at      DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (user_id),
  CONSTRAINT fk_profiles_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS learning_goals (
  id                      VARCHAR(64)  NOT NULL,
  user_id                 VARCHAR(64)  NOT NULL,
  title                   VARCHAR(255) NOT NULL,
  goal_type               VARCHAR(32)  NOT NULL DEFAULT 'skill_learning',
  target_outcomes         TEXT         NOT NULL,
  target_date             DATE         NULL,
  duration_weeks     INT         NULL,
  weekly_available_minutes INT         NULL,
  current_level           VARCHAR(64)  NULL,
  constraints             TEXT         NOT NULL,
  status                  VARCHAR(32)  NOT NULL DEFAULT 'active',
  created_at              DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY ix_goals_user (user_id),
  CONSTRAINT fk_goals_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS capability_evidence (
  id               VARCHAR(64) NOT NULL,
  user_id          VARCHAR(64) NOT NULL,
  concept_id       VARCHAR(64) NULL,
  skill_id         VARCHAR(64) NULL,
  evidence_type    VARCHAR(32) NOT NULL DEFAULT 'UNKNOWN',
  capability_state VARCHAR(32) NOT NULL DEFAULT 'unknown',
  source_id        VARCHAR(64) NULL,
  source_note      TEXT        NULL,
  observed_at      DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY ix_evidence_user (user_id, concept_id),
  CONSTRAINT fk_evidence_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS learning_plans (
  id           VARCHAR(64) NOT NULL,
  user_id      VARCHAR(64) NOT NULL,
  goal_id      VARCHAR(64) NULL,
  version      INT        NOT NULL DEFAULT 1,
  status       VARCHAR(32) NOT NULL DEFAULT 'draft',
  assumptions  TEXT       NOT NULL,
  lock_version INT        NOT NULL DEFAULT 1,
  created_at   DATETIME   NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at   DATETIME   NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY ix_plans_user (user_id),
  KEY ix_plans_goal (goal_id),
  CONSTRAINT fk_plans_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
  CONSTRAINT fk_plans_goal FOREIGN KEY (goal_id) REFERENCES learning_goals(id) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS learning_plan_stages (
  id                VARCHAR(64)  NOT NULL,
  plan_id           VARCHAR(64)  NOT NULL,
  sequence          INT          NOT NULL,
  title             VARCHAR(255) NOT NULL,
  objective         TEXT         NULL,
  success_criteria  TEXT         NOT NULL,
  PRIMARY KEY (id),
  KEY ix_stage_plan (plan_id, sequence),
  CONSTRAINT fk_stages_plan FOREIGN KEY (plan_id) REFERENCES learning_plans(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS learning_tasks (
  id                   VARCHAR(64)  NOT NULL,
  stage_id             VARCHAR(64)  NOT NULL,
  title                VARCHAR(255) NOT NULL,
  estimated_minutes    INT          NULL,
  status               VARCHAR(32)  NOT NULL DEFAULT 'pending',
  completion_criteria  TEXT         NOT NULL,
  evidence_required    TEXT         NOT NULL,
  depends_on           TEXT         NOT NULL,
  created_at           DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY ix_task_stage (stage_id),
  CONSTRAINT fk_tasks_stage FOREIGN KEY (stage_id) REFERENCES learning_plan_stages(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 任务引用资源：ON DELETE RESTRICT —— 资源删除不能级联删掉计划历史（§2.4 约束 7）
CREATE TABLE IF NOT EXISTS learning_task_resources (
  id          VARCHAR(64) NOT NULL,
  task_id     VARCHAR(64) NOT NULL,
  resource_id VARCHAR(64) NOT NULL,
  PRIMARY KEY (id),
  KEY ix_task_resources_task (task_id),
  CONSTRAINT fk_task_resources_task FOREIGN KEY (task_id) REFERENCES learning_tasks(id) ON DELETE CASCADE,
  CONSTRAINT fk_task_resources_resource FOREIGN KEY (resource_id) REFERENCES resources(id) ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS learning_task_concepts (
  id         VARCHAR(64) NOT NULL,
  task_id    VARCHAR(64) NOT NULL,
  concept_id VARCHAR(64) NOT NULL,
  PRIMARY KEY (id),
  KEY ix_task_concepts_task (task_id),
  CONSTRAINT fk_task_concepts_task FOREIGN KEY (task_id) REFERENCES learning_tasks(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS learning_task_skills (
  id       VARCHAR(64) NOT NULL,
  task_id  VARCHAR(64) NOT NULL,
  skill_id VARCHAR(64) NOT NULL,
  PRIMARY KEY (id),
  KEY ix_task_skills_task (task_id),
  CONSTRAINT fk_task_skills_task FOREIGN KEY (task_id) REFERENCES learning_tasks(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS learning_activities (
  id            VARCHAR(64) NOT NULL,
  user_id       VARCHAR(64) NOT NULL,
  task_id       VARCHAR(64) NULL,
  activity_type VARCHAR(32) NOT NULL,
  detail        TEXT        NOT NULL,
  created_at    DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY ix_activities_user (user_id),
  CONSTRAINT fk_activities_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ── 审计与反馈 ──────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS audit_events (
  id          VARCHAR(64) NOT NULL,
  actor_type  VARCHAR(32) NOT NULL DEFAULT 'user',
  actor_id    VARCHAR(64) NULL,
  action      VARCHAR(64) NOT NULL,
  target_type VARCHAR(32) NOT NULL,
  target_id   VARCHAR(64) NULL,
  reason      TEXT        NOT NULL,
  result      TEXT        NOT NULL,
  case_no     VARCHAR(64) NULL,
  trace_id    VARCHAR(64) NULL,
  detail      TEXT        NOT NULL,
  created_at  DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY ix_audit_target (target_type, target_id),
  KEY ix_audit_actor (actor_type, actor_id),
  KEY ix_audit_created (created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 反馈闭环（§10.3.2）：误判反馈必须能归因到具体规则
CREATE TABLE IF NOT EXISTS agent_feedback (
  id              VARCHAR(64) NOT NULL,
  agent_name      VARCHAR(32) NOT NULL,
  run_id          VARCHAR(64) NULL,
  request_id      VARCHAR(64) NULL,
  user_id         VARCHAR(64) NULL,
  target_type     VARCHAR(32) NOT NULL,
  target_id       VARCHAR(64) NOT NULL,
  feedback_type   VARCHAR(32) NOT NULL,
  reason_code     VARCHAR(32) NOT NULL,
  reason_text     TEXT        NULL,
  matched_rule_id VARCHAR(64) NULL,
  rule_version    VARCHAR(64) NULL,
  severity        VARCHAR(16) NOT NULL DEFAULT 'low',
  status          VARCHAR(32) NOT NULL DEFAULT 'new',
  triaged_by      VARCHAR(64) NULL,
  triaged_at      DATETIME    NULL,
  resolution_note TEXT        NULL,
  created_at      DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY ix_feedback_agent (agent_name, status),
  KEY ix_feedback_target (target_type, target_id),
  KEY ix_feedback_rule (matched_rule_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS agent_runs (
  id              VARCHAR(64) NOT NULL,
  agent_name      VARCHAR(32) NOT NULL,
  agent_version   VARCHAR(64) NULL,
  prompt_version  VARCHAR(64) NULL,
  model_profile   VARCHAR(64) NULL,
  model_name      VARCHAR(64) NULL,
  request_id      VARCHAR(64) NULL,
  trace_id        VARCHAR(64) NULL,
  user_id         VARCHAR(64) NULL,
  input_digest    VARCHAR(64) NULL,
  tools_called    TEXT        NULL,
  duration_ms     INT         NULL,
  token_usage     INT         NULL,
  cost            DOUBLE      NULL,
  final_status    VARCHAR(32) NULL,
  error_code      VARCHAR(64) NULL,
  output_valid    TINYINT(1)  NULL,
  created_at      DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY ix_runs_agent (agent_name, created_at),
  KEY ix_runs_request (request_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ── Agent 运行配置（平台级）────────────────────────────────
-- 三个 Agent 的适用范围、置信度阈值与启停状态。
-- 这些是**平台配置**：管理员在管理端调了之后必须真的生效，
-- 不能刷新一下就回到默认值 —— 所以要有服务端存储。
CREATE TABLE IF NOT EXISTS agent_configs (
  agent_key   VARCHAR(64) NOT NULL,
  enabled     TINYINT(1)  NOT NULL DEFAULT 1,
  threshold   DOUBLE      NOT NULL DEFAULT 0.5,
  scope       VARCHAR(255) NOT NULL DEFAULT '',
  note        TEXT        NULL,
  updated_by  VARCHAR(64) NULL,
  updated_at  DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (agent_key)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ── 邮箱验证码（注册 / 其他邮箱验证用途）────────────────────────
CREATE TABLE IF NOT EXISTS email_verification_codes (
  id          VARCHAR(64)  NOT NULL,
  email       VARCHAR(255) NOT NULL,
  purpose     VARCHAR(32)  NOT NULL DEFAULT 'register',
  code_hash   VARCHAR(128) NOT NULL,
  salt        VARCHAR(64)  NOT NULL,
  expires_at  DATETIME     NOT NULL,
  consumed_at DATETIME     NULL,
  attempts    INT          NOT NULL DEFAULT 0,
  request_ip  VARCHAR(64)  NOT NULL DEFAULT '',
  created_at  DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY ix_email_codes_lookup (email, purpose, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ── Agent 提示词版本（只追加，不覆盖旧版）──────────────────────
CREATE TABLE IF NOT EXISTS agent_prompt_versions (
  id            VARCHAR(64)  NOT NULL,
  agent_key     VARCHAR(32)  NOT NULL,
  version       INT          NOT NULL,
  system_prompt TEXT         NOT NULL,
  change_reason VARCHAR(500) NOT NULL DEFAULT '',
  created_by    VARCHAR(64)  NULL,
  created_at    DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uq_agent_prompt_version (agent_key, version),
  KEY ix_agent_prompt_agent_created (agent_key, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ── 模型服务（LLM Provider）────────────────────────────────────
-- 管理员可在管理端切换平台使用的模型服务（设计书 §7.8 的延伸）。
-- api_key_enc 存的是**加密后**的密钥（服务层用应用 SECRET_KEY 派生密钥加密），
-- 绝不明文落库，接口只回掩码。
-- protocol：anthropic（/v1/messages）或 openai（/v1/chat/completions）
CREATE TABLE IF NOT EXISTS llm_providers (
  id              VARCHAR(64)  NOT NULL,
  code            VARCHAR(64)  NOT NULL,
  name            VARCHAR(128) NOT NULL,
  protocol        VARCHAR(16)  NOT NULL DEFAULT 'openai',
  base_url        VARCHAR(512) NOT NULL DEFAULT '',
  api_key_enc     TEXT         NOT NULL,
  default_model   VARCHAR(128) NOT NULL DEFAULT '',
  enabled         TINYINT(1)   NOT NULL DEFAULT 1,
  is_active       TINYINT(1)   NOT NULL DEFAULT 0,
  is_builtin      TINYINT(1)   NOT NULL DEFAULT 0,
  sort_order      INT          NOT NULL DEFAULT 100,
  note            TEXT         NULL,
  created_at      DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at      DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uq_llm_provider_code (code),
  KEY ix_llm_providers_active (is_active)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ══════════════════════════════════════════════════════════════
-- 站内通知（M16）
--
-- 设计书 §10.5：审核结论、入组结果、公告等要「送达正确用户」。
-- dedupe_key：重复操作不重复发（UNIQUE(user_id, dedupe_key)）。
-- read_at：已读时间（跨会话持久化）。
-- ══════════════════════════════════════════════════════════════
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

-- ══════════════════════════════════════════════════════════════
-- 账号恢复 / 教师资格确认 / 隐私设置（V1.0 M16）
-- ══════════════════════════════════════════════════════════════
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

-- ══════════════════════════════════════════════════════════════
-- 用户协议版本记录（R05）
-- 注册/重新确认时记录同意的协议版本（AGREEMENT_VERSION）。
-- UNIQUE(user_id, version)：同一版本只记一次；改版后新增一行保留历史。
-- ══════════════════════════════════════════════════════════════
CREATE TABLE IF NOT EXISTS user_agreements (
  id         VARCHAR(64) NOT NULL,
  user_id    VARCHAR(64) NOT NULL,
  version    VARCHAR(32) NOT NULL,
  agreed_at  DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uq_user_agreement_version (user_id, version),
  CONSTRAINT fk_user_agreements_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;


-- ══════════════════════════════════════════════════════════════
-- 本人最近阅读记录（批次 5 · 续读）
-- 仅本人可见；资源撤权/撤回后接口不再返回受限标题。
-- ══════════════════════════════════════════════════════════════
CREATE TABLE IF NOT EXISTS reading_history (
  user_id     VARCHAR(64) NOT NULL,
  resource_id VARCHAR(64) NOT NULL,
  version     INT         NULL,
  paragraph   INT         NOT NULL DEFAULT 0,
  progress    DOUBLE      NOT NULL DEFAULT 0,
  opened_at   DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at  DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (user_id, resource_id),
  KEY ix_reading_history_user_time (user_id, updated_at),
  CONSTRAINT fk_reading_history_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
  CONSTRAINT fk_reading_history_resource FOREIGN KEY (resource_id) REFERENCES resources(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ══════════════════════════════════════════════════════════════
-- 学习计划确认幂等记录（批次 5）
-- 同一请求标识重复确认只落一份计划。
-- ══════════════════════════════════════════════════════════════
CREATE TABLE IF NOT EXISTS learning_plan_confirm_requests (
  request_id VARCHAR(64) NOT NULL,
  user_id    VARCHAR(64) NOT NULL,
  plan_id    VARCHAR(64) NOT NULL,
  created_at DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (request_id),
  KEY ix_plan_confirm_user (user_id),
  CONSTRAINT fk_plan_confirm_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
  CONSTRAINT fk_plan_confirm_plan FOREIGN KEY (plan_id) REFERENCES learning_plans(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
