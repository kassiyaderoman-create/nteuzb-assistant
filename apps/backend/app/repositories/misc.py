"""Feedback, audit log, analytics events and sync-run records."""

from __future__ import annotations

import json
from typing import Any

from ..db import Conn, utcnow

FEEDBACK_CATEGORIES = {"bug": "Xato", "suggestion": "Taklif", "content": "Kontent", "other": "Boshqa"}
FEEDBACK_STATUSES = ("new", "reviewed", "resolved", "flagged")
EVENT_KINDS = {"open_section", "view_item", "favorite_add", "favorite_remove", "copy_code", "open_link", "search"}


def create_feedback(conn: Conn, user_id: int | None, source: str, category: str, message: str) -> dict[str, Any]:
    now = utcnow()
    row = conn.one("INSERT INTO feedback (user_id, source, category, message, status, created_at, updated_at) "
                   "VALUES (?, ?, ?, ?, 'new', ?, ?) RETURNING id, category, status, created_at",
                   (user_id, source, category, message, now, now))
    assert row is not None
    return row


def recent_feedback_count(conn: Conn, user_id: int, since: str) -> int:
    return int(conn.scalar("SELECT COUNT(*) AS n FROM feedback WHERE user_id = ? AND created_at >= ?", (user_id, since)) or 0)


def audit(conn: Conn, actor: str, role: str, action: str, target_type: str | None = None, target_id: str | None = None,
          details: dict[str, Any] | None = None, ip: str | None = None) -> None:
    conn.execute("INSERT INTO audit_logs (actor, role, action, target_type, target_id, details, ip, created_at) "
                 "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                 (actor, role, action, target_type, target_id,
                  json.dumps(details, ensure_ascii=False)[:4000] if details else None, ip, utcnow()))


def record_event(conn: Conn, user_id: int | None, surface: str, kind: str, item_type: str | None, item_id: str | None) -> None:
    conn.execute("INSERT INTO events (user_id, surface, kind, item_type, item_id, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                 (user_id, surface, kind, item_type, item_id, utcnow()))


def record_sync_run(conn: Conn, job: str, trigger: str, ok: bool, detail: str, started_at: str) -> None:
    conn.execute("INSERT INTO sync_runs (job, trigger, ok, detail, started_at, finished_at) VALUES (?, ?, ?, ?, ?, ?)",
                 (job, trigger, 1 if ok else 0, detail[:2000], started_at, utcnow()))
