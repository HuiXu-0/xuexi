-- 0002 · 用户协议版本记录（R05）
--
-- 注册只校验 agreement=True 不记版本 —— 协议改版后无法证明用户同意的是哪一版。
-- 这张表按 (user_id, version) 记录谁在什么时候同意了哪一版。

CREATE TABLE IF NOT EXISTS user_agreements (
  id         VARCHAR(64) NOT NULL,
  user_id    VARCHAR(64) NOT NULL,
  version    VARCHAR(32) NOT NULL,
  agreed_at  DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uq_user_agreement_version (user_id, version),
  CONSTRAINT fk_user_agreements_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
