from __future__ import annotations

from typing import Any

from ..db import Conn, utcnow

ITEM_TYPES = {"news": "Yangiliklar", "character": "Personajlar", "arc": "Arclar", "guide": "Qo‘llanmalar",
              "video": "Videolar"}
MAX_FAVORITES = 500


def list_favorites(conn: Conn, user_id: int, item_type: str | None = None) -> list[dict[str, Any]]:
    if item_type:
        return conn.all("SELECT id, item_type, item_id, title, created_at FROM favorites WHERE user_id = ? AND item_type = ? "
                        "ORDER BY created_at DESC, id DESC", (user_id, item_type))
    return conn.all("SELECT id, item_type, item_id, title, created_at FROM favorites WHERE user_id = ? "
                    "ORDER BY created_at DESC, id DESC", (user_id,))


def add_favorite(conn: Conn, user_id: int, item_type: str, item_id: str, title: str) -> tuple[dict[str, Any], bool]:
    existing = conn.one("SELECT id, item_type, item_id, title, created_at FROM favorites WHERE user_id = ? AND item_type = ? "
                        "AND item_id = ?", (user_id, item_type, item_id))
    if existing:
        return existing, False
    if conn.scalar("SELECT COUNT(*) AS n FROM favorites WHERE user_id = ?", (user_id,)) >= MAX_FAVORITES:
        raise OverflowError("too many favorites")
    conn.execute("INSERT INTO favorites (user_id, item_type, item_id, title, created_at) VALUES (?, ?, ?, ?, ?)",
                 (user_id, item_type, item_id, title, utcnow()))
    row = conn.one("SELECT id, item_type, item_id, title, created_at FROM favorites WHERE user_id = ? AND item_type = ? "
                   "AND item_id = ?", (user_id, item_type, item_id))
    assert row is not None
    return row, True


def remove_favorite(conn: Conn, user_id: int, favorite_id: int) -> bool:
    """Deletes only when the favorite belongs to user_id (no cross-user deletes)."""
    return conn.execute("DELETE FROM favorites WHERE id = ? AND user_id = ?", (favorite_id, user_id)).rowcount > 0


def remove_by_item(conn: Conn, user_id: int, item_type: str, item_id: str) -> bool:
    return conn.execute("DELETE FROM favorites WHERE user_id = ? AND item_type = ? AND item_id = ?",
                        (user_id, item_type, item_id)).rowcount > 0
