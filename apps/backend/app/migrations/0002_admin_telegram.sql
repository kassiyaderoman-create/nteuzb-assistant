-- Telegram sign-in to the admin panel: an admin links their Telegram account once with /admin <password>;
-- afterwards /admin in the bot issues a single-use, short-lived login link.
CREATE TABLE admin_telegram_links (
  telegram_id BIGINT PRIMARY KEY,
  admin_user_id BIGINT REFERENCES admin_users (id) ON DELETE CASCADE,
  actor TEXT NOT NULL,
  credential_fp TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE admin_login_tokens (
  token_hash TEXT PRIMARY KEY,
  telegram_id BIGINT NOT NULL,
  created_at TEXT NOT NULL,
  expires_at TEXT NOT NULL
);

CREATE INDEX idx_admin_login_tokens_expiry ON admin_login_tokens (expires_at);
