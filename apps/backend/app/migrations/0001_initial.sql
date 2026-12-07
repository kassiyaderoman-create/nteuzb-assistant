-- NTEUZB Assistant initial schema. Portable between SQLite and PostgreSQL.
-- Timestamps are ISO-8601 UTC strings; booleans are 0/1 integers.
-- Game content (news, characters, arcs, promo codes, guides, videos) is NOT
-- stored here: it lives in the website's Netlify Blobs store and is read
-- through the content adapter, so there is a single source of truth.

CREATE TABLE users (
  id {{IDENTITY}},
  telegram_id BIGINT NOT NULL UNIQUE,
  username TEXT,
  first_name TEXT,
  last_name TEXT,
  language_code TEXT,
  is_blocked INTEGER NOT NULL DEFAULT 0,
  blocked_reason TEXT,
  bot_blocked INTEGER NOT NULL DEFAULT 0,
  first_source TEXT NOT NULL,
  created_at TEXT NOT NULL,
  last_seen_at TEXT NOT NULL,
  last_bot_at TEXT,
  last_miniapp_at TEXT
);

CREATE INDEX idx_users_created ON users (created_at);
CREATE INDEX idx_users_last_seen ON users (last_seen_at);
CREATE INDEX idx_users_username ON users (username);

CREATE TABLE notification_preferences (
  user_id BIGINT PRIMARY KEY REFERENCES users (id) ON DELETE CASCADE,
  news INTEGER NOT NULL DEFAULT 1,
  promocodes INTEGER NOT NULL DEFAULT 1,
  updates INTEGER NOT NULL DEFAULT 1,
  announcements INTEGER NOT NULL DEFAULT 1,
  updated_at TEXT NOT NULL
);

CREATE TABLE favorites (
  id {{IDENTITY}},
  user_id BIGINT NOT NULL REFERENCES users (id) ON DELETE CASCADE,
  item_type TEXT NOT NULL,
  item_id TEXT NOT NULL,
  title TEXT NOT NULL,
  created_at TEXT NOT NULL,
  UNIQUE (user_id, item_type, item_id)
);

CREATE INDEX idx_favorites_item ON favorites (item_type, item_id);

CREATE TABLE broadcasts (
  id {{IDENTITY}},
  title TEXT NOT NULL,
  body TEXT NOT NULL,
  url TEXT,
  image_url TEXT,
  audience TEXT NOT NULL,
  status TEXT NOT NULL,
  scheduled_at TEXT,
  created_by TEXT NOT NULL,
  created_at TEXT NOT NULL,
  confirmed_at TEXT,
  confirmed_by TEXT,
  started_at TEXT,
  finished_at TEXT,
  recipients INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX idx_broadcasts_status ON broadcasts (status, scheduled_at);

CREATE TABLE notifications (
  id {{IDENTITY}},
  user_id BIGINT NOT NULL REFERENCES users (id) ON DELETE CASCADE,
  kind TEXT NOT NULL,
  dedup_key TEXT NOT NULL,
  title TEXT NOT NULL,
  body TEXT NOT NULL,
  url TEXT,
  image_url TEXT,
  broadcast_id BIGINT REFERENCES broadcasts (id) ON DELETE SET NULL,
  status TEXT NOT NULL,
  attempts INTEGER NOT NULL DEFAULT 0,
  last_error TEXT,
  next_attempt_at TEXT NOT NULL,
  created_at TEXT NOT NULL,
  sent_at TEXT,
  UNIQUE (user_id, dedup_key)
);

CREATE INDEX idx_notifications_queue ON notifications (status, next_attempt_at);
CREATE INDEX idx_notifications_user ON notifications (user_id, created_at);
CREATE INDEX idx_notifications_broadcast ON notifications (broadcast_id, status);

CREATE TABLE content_seen (
  item_type TEXT NOT NULL,
  item_id TEXT NOT NULL,
  first_seen_at TEXT NOT NULL,
  PRIMARY KEY (item_type, item_id)
);

CREATE TABLE feedback (
  id {{IDENTITY}},
  user_id BIGINT REFERENCES users (id) ON DELETE SET NULL,
  source TEXT NOT NULL,
  category TEXT NOT NULL,
  message TEXT NOT NULL,
  status TEXT NOT NULL,
  admin_note TEXT,
  reply TEXT,
  replied_at TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE INDEX idx_feedback_status ON feedback (status, created_at);

CREATE TABLE admin_users (
  id {{IDENTITY}},
  username TEXT NOT NULL UNIQUE,
  password_hash TEXT NOT NULL,
  role TEXT NOT NULL,
  is_active INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL,
  created_by TEXT NOT NULL,
  last_login_at TEXT
);

CREATE TABLE admin_sessions (
  token_hash TEXT PRIMARY KEY,
  admin_user_id BIGINT REFERENCES admin_users (id) ON DELETE CASCADE,
  actor TEXT NOT NULL,
  role TEXT NOT NULL,
  csrf_token TEXT NOT NULL,
  credential_fp TEXT NOT NULL,
  created_at TEXT NOT NULL,
  expires_at TEXT NOT NULL,
  ip TEXT
);

CREATE INDEX idx_admin_sessions_expiry ON admin_sessions (expires_at);

CREATE TABLE audit_logs (
  id {{IDENTITY}},
  actor TEXT NOT NULL,
  role TEXT NOT NULL,
  action TEXT NOT NULL,
  target_type TEXT,
  target_id TEXT,
  details TEXT,
  ip TEXT,
  created_at TEXT NOT NULL
);

CREATE INDEX idx_audit_created ON audit_logs (created_at);

CREATE TABLE sync_runs (
  id {{IDENTITY}},
  job TEXT NOT NULL,
  trigger TEXT NOT NULL,
  ok INTEGER NOT NULL,
  detail TEXT,
  started_at TEXT NOT NULL,
  finished_at TEXT NOT NULL
);

CREATE INDEX idx_sync_runs_job ON sync_runs (job, started_at);

CREATE TABLE events (
  id {{IDENTITY}},
  user_id BIGINT REFERENCES users (id) ON DELETE SET NULL,
  surface TEXT NOT NULL,
  kind TEXT NOT NULL,
  item_type TEXT,
  item_id TEXT,
  created_at TEXT NOT NULL
);

CREATE INDEX idx_events_created ON events (created_at);
CREATE INDEX idx_events_kind ON events (kind, item_type, created_at);

CREATE TABLE worker_locks (
  name TEXT PRIMARY KEY,
  owner TEXT NOT NULL,
  expires_at TEXT NOT NULL
)
