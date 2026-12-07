-- Group chats the bot was added to, and their announcement queue (new promo codes and news).
CREATE TABLE group_chats (
  chat_id BIGINT PRIMARY KEY,
  title TEXT,
  chat_type TEXT NOT NULL,
  is_active INTEGER NOT NULL DEFAULT 1,
  announce_promos INTEGER NOT NULL DEFAULT 1,
  announce_news INTEGER NOT NULL DEFAULT 1,
  added_by BIGINT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE group_notifications (
  id {{IDENTITY}},
  chat_id BIGINT NOT NULL REFERENCES group_chats (chat_id) ON DELETE CASCADE,
  kind TEXT NOT NULL,
  dedup_key TEXT NOT NULL,
  title TEXT NOT NULL,
  body TEXT NOT NULL,
  url TEXT,
  image_url TEXT,
  status TEXT NOT NULL,
  attempts INTEGER NOT NULL DEFAULT 0,
  last_error TEXT,
  next_attempt_at TEXT NOT NULL,
  created_at TEXT NOT NULL,
  sent_at TEXT,
  UNIQUE (chat_id, dedup_key)
);

CREATE INDEX idx_group_notifications_due ON group_notifications (status, next_attempt_at);
