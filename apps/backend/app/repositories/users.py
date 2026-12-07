from __future__ import annotations

from typing import Any

from ..db import Conn, utcnow
from ..security.telegram_auth import TelegramIdentity

PREF_FIELDS = ("news", "promocodes", "updates", "announcements")


def upsert_telegram_user(conn: Conn, identity: TelegramIdentity, source: str) -> tuple[dict[str, Any], bool]:
    """Insert or refresh a user keyed by telegram_id. Returns (user, is_new). Never duplicates."""
    now = utcnow()
    surface_column = "last_bot_at" if source == "bot" else "last_miniapp_at"
    existing = conn.one("SELECT id FROM users WHERE telegram_id = ?", (identity.telegram_id,))
    conn.execute(
        f"""INSERT INTO users (telegram_id, username, first_name, last_name, language_code, first_source,
                               created_at, last_seen_at, {surface_column})
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (telegram_id) DO UPDATE SET
              username = excluded.username, first_name = excluded.first_name, last_name = excluded.last_name,
              language_code = COALESCE(excluded.language_code, users.language_code),
              last_seen_at = excluded.last_seen_at, {surface_column} = excluded.last_seen_at""",
        (identity.telegram_id, identity.username, identity.first_name, identity.last_name, identity.language_code,
         source, now, now, now),
    )
    user = conn.one("SELECT * FROM users WHERE telegram_id = ?", (identity.telegram_id,))
    assert user is not None
    conn.execute("INSERT INTO notification_preferences (user_id, updated_at) VALUES (?, ?) ON CONFLICT (user_id) DO NOTHING",
                 (user["id"], now))
    if source == "bot" and user["bot_blocked"]:
        conn.execute("UPDATE users SET bot_blocked = 0 WHERE id = ?", (user["id"],))
        user["bot_blocked"] = 0
    return user, existing is None


def get_user(conn: Conn, user_id: int) -> dict[str, Any] | None:
    return conn.one("SELECT * FROM users WHERE id = ?", (user_id,))


def get_by_telegram(conn: Conn, telegram_id: int) -> dict[str, Any] | None:
    return conn.one("SELECT * FROM users WHERE telegram_id = ?", (telegram_id,))


def get_preferences(conn: Conn, user_id: int) -> dict[str, Any]:
    row = conn.one("SELECT news, promocodes, updates, announcements, updated_at FROM notification_preferences WHERE user_id = ?",
                   (user_id,))
    if row is None:
        conn.execute("INSERT INTO notification_preferences (user_id, updated_at) VALUES (?, ?)", (user_id, utcnow()))
        row = conn.one("SELECT news, promocodes, updates, announcements, updated_at FROM notification_preferences WHERE user_id = ?",
                       (user_id,))
    assert row is not None
    return {**{field: bool(row[field]) for field in PREF_FIELDS}, "updated_at": row["updated_at"]}


def update_preferences(conn: Conn, user_id: int, changes: dict[str, bool]) -> dict[str, Any]:
    get_preferences(conn, user_id)
    fields = [field for field in PREF_FIELDS if field in changes]
    if fields:
        assignments = ", ".join(f"{field} = ?" for field in fields)  # field names come from the fixed whitelist
        conn.execute(f"UPDATE notification_preferences SET {assignments}, updated_at = ? WHERE user_id = ?",
                     (*[1 if changes[field] else 0 for field in fields], utcnow(), user_id))
    return get_preferences(conn, user_id)


def delete_user(conn: Conn, user_id: int) -> None:
    conn.execute("DELETE FROM users WHERE id = ?", (user_id,))


def public_profile(user: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": user["id"], "telegram_id": user["telegram_id"], "username": user["username"],
        "first_name": user["first_name"], "last_name": user["last_name"], "language_code": user["language_code"],
        "registered_at": user["created_at"], "last_seen_at": user["last_seen_at"],
        "uses_bot": bool(user["last_bot_at"]), "uses_miniapp": bool(user["last_miniapp_at"]),
    }
