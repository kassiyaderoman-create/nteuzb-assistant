"""Notifications: new-content detection, broadcasts and the rate-limited sender.

Guarantees
- Deduplication: notifications has UNIQUE(user_id, dedup_key); enqueueing the
  same news item, promo code or broadcast twice is a no-op.
- Preferences are respected at enqueue time; blocked users are skipped.
- Sending is paced below Telegram's ~30 messages/second limit, honours 429
  retry_after, and marks users who blocked the bot (403) so they are skipped.
- Only one instance sends at a time (worker_locks lease).
"""

from __future__ import annotations

import html
import logging
import os
import socket
from datetime import datetime, timedelta, timezone
from typing import Any

import anyio

from shared.telegram_api import TelegramApi, TelegramError
from ..content.service import ContentService, ContentUnavailable
from ..db import Conn, Database, utcnow
from ..repositories import misc

log = logging.getLogger("nteuzb.notify")
MAX_ATTEMPTS = 5
AUDIENCES = {"all": None, "news": "news", "promocodes": "promocodes", "updates": "updates", "announcements": "announcements"}
WORKER_ID = f"{socket.gethostname()}:{os.getpid()}"


def iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def now_dt() -> datetime:
    return datetime.now(timezone.utc)


def recipients_sql(audience: str) -> tuple[str, tuple[Any, ...]]:
    column = AUDIENCES[audience]
    base = ("SELECT u.id FROM users u JOIN notification_preferences p ON p.user_id = u.id "
            "WHERE u.is_blocked = 0 AND u.bot_blocked = 0 AND u.last_bot_at IS NOT NULL")
    # column comes from the fixed AUDIENCES whitelist, never from input
    return (base + (f" AND p.{column} = 1" if column else ""), ())


def count_recipients(conn: Conn, audience: str) -> int:
    sql, params = recipients_sql(audience)
    return int(conn.scalar(f"SELECT COUNT(*) AS n FROM ({sql}) r", params) or 0)


def enqueue(conn: Conn, audience: str, kind: str, dedup_key: str, title: str, body: str, url: str | None,
            image_url: str | None = None, broadcast_id: int | None = None) -> int:
    """Queue one message per eligible user. Returns how many new rows were queued."""
    sql, params = recipients_sql(audience)
    now = utcnow()
    before = int(conn.scalar("SELECT COUNT(*) AS n FROM notifications WHERE dedup_key = ?", (dedup_key,)) or 0)
    conn.execute(
        "INSERT INTO notifications (user_id, kind, dedup_key, title, body, url, image_url, broadcast_id, status, "
        "next_attempt_at, created_at) "
        "SELECT r.id, CAST(? AS TEXT), CAST(? AS TEXT), CAST(? AS TEXT), CAST(? AS TEXT), CAST(? AS TEXT), "
        f"CAST(? AS TEXT), CAST(? AS BIGINT), 'pending', CAST(? AS TEXT), CAST(? AS TEXT) FROM ({sql}) r "
        "WHERE 1 = 1 ON CONFLICT (user_id, dedup_key) DO NOTHING",
        (kind, dedup_key, title, body, url, image_url, broadcast_id, now, now, *params),
    )
    after = int(conn.scalar("SELECT COUNT(*) AS n FROM notifications WHERE dedup_key = ?", (dedup_key,)) or 0)
    return after - before


def enqueue_for_user(conn: Conn, user_id: int, kind: str, dedup_key: str, title: str, body: str, url: str | None = None) -> bool:
    now = utcnow()
    cursor = conn.execute(
        "INSERT INTO notifications (user_id, kind, dedup_key, title, body, url, status, next_attempt_at, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, 'pending', ?, ?) ON CONFLICT (user_id, dedup_key) DO NOTHING",
        (user_id, kind, dedup_key, title, body, url, now, now))
    return cursor.rowcount > 0


def enqueue_groups(conn: Conn, flag: str, kind: str, dedup_key: str, title: str, body: str, url: str | None,
                   image_url: str | None = None) -> int:
    """Queue one announcement per active group that wants this kind (flag: announce_promos / announce_news)."""
    column = {"announce_promos": "announce_promos", "announce_news": "announce_news"}[flag]  # whitelist
    now = utcnow()
    before = int(conn.scalar("SELECT COUNT(*) AS n FROM group_notifications WHERE dedup_key = ?", (dedup_key,)) or 0)
    conn.execute(
        "INSERT INTO group_notifications (chat_id, kind, dedup_key, title, body, url, image_url, status, next_attempt_at, "
        "created_at) SELECT g.chat_id, CAST(? AS TEXT), CAST(? AS TEXT), CAST(? AS TEXT), CAST(? AS TEXT), CAST(? AS TEXT), "
        f"CAST(? AS TEXT), 'pending', CAST(? AS TEXT), CAST(? AS TEXT) FROM group_chats g WHERE g.is_active = 1 AND g.{column} = 1 "
        "ON CONFLICT (chat_id, dedup_key) DO NOTHING",
        (kind, dedup_key, title, body, url, image_url, now, now))
    after = int(conn.scalar("SELECT COUNT(*) AS n FROM group_notifications WHERE dedup_key = ?", (dedup_key,)) or 0)
    return after - before


def render_message(title: str, body: str, url: str | None) -> tuple[str, dict[str, Any] | None]:
    text = f"<b>{html.escape(title)}</b>"
    if body:
        text += "\n\n" + html.escape(body)
    markup = {"inline_keyboard": [[{"text": "Batafsil", "url": url}]]} if url and url.startswith("https://") else None
    return text, markup


# --- new content detection ---------------------------------------------------------

async def detect_new_content(db: Database, content: ContentService, freshness_days: int = 3) -> dict[str, int]:
    """Queue notifications for news and promo codes not seen before.

    On the very first run every existing item is recorded silently, so a fresh
    deployment never floods users with the archive.
    """
    try:
        news = await content.news()
        promos = await content.promocodes()
    except ContentUnavailable:
        return {"queued": 0, "new_items": 0, "error": 1}
    cutoff = (now_dt() + timedelta(hours=5) - timedelta(days=freshness_days)).strftime("%Y-%m-%d")

    def work(conn: Conn) -> dict[str, int]:
        queued = new_items = 0
        for item_type, items in (("news", news), ("promo", [p for p in promos if p["status"] == "active"])):
            first_run = not conn.scalar("SELECT COUNT(*) AS n FROM content_seen WHERE item_type = ? AND item_id = '__init__'",
                                        (item_type,))
            if first_run:
                conn.execute("INSERT INTO content_seen (item_type, item_id, first_seen_at) VALUES (?, '__init__', ?)",
                             (item_type, utcnow()))
            for item in items:
                key = item["id"] if item_type == "news" else item["code"].upper()
                inserted = conn.execute("INSERT INTO content_seen (item_type, item_id, first_seen_at) VALUES (?, ?, ?) "
                                        "ON CONFLICT (item_type, item_id) DO NOTHING", (item_type, key, utcnow())).rowcount
                if not inserted or first_run:
                    continue
                new_items += 1
                if item_type == "news":
                    if item["date"] < cutoff:
                        continue
                    audience = "updates" if item["category"] in ("update", "maintenance") else "news"
                    queued += enqueue(conn, audience, "news", f"news:{key}", item["title"], item["description"][:600],
                                      item["url"], item.get("image"))
                    queued += enqueue_groups(conn, "announce_news", "news", f"news:{key}", "📰 " + item["title"],
                                             item["description"][:600], item["url"], item.get("image"))
                else:
                    expiry = f"Amal qilish muddati: {item['expiry']} (Toshkent vaqti)" if item["expiry"] else \
                        "Amal qilish muddati ko‘rsatilmagan."
                    queued += enqueue(conn, "promocodes", "promocode", f"promo:{key}", f"Yangi promokod: {item['code']}",
                                      expiry, item["source_url"])
                    queued += enqueue_groups(conn, "announce_promos", "promocode", f"promo:{key}",
                                             f"🎁 Yangi promokod: {item['code']}",
                                             expiry + "\nO‘yinda: Sozlamalar → Promokod.", item["source_url"])
        return {"queued": queued, "new_items": new_items}

    return await db.run(work)


# --- broadcasts ------------------------------------------------------------------------

def start_due_broadcasts(conn: Conn) -> list[int]:
    now = utcnow()
    started = []
    for row in conn.all("SELECT id FROM broadcasts WHERE status = 'scheduled' AND scheduled_at <= ? ORDER BY scheduled_at",
                        (now,)):
        claimed = conn.execute("UPDATE broadcasts SET status = 'sending', started_at = ? WHERE id = ? AND status = 'scheduled'",
                               (now, row["id"])).rowcount
        if not claimed:
            continue
        broadcast = conn.one("SELECT * FROM broadcasts WHERE id = ?", (row["id"],))
        assert broadcast is not None
        count = enqueue(conn, broadcast["audience"], "broadcast", f"broadcast:{broadcast['id']}", broadcast["title"],
                        broadcast["body"], broadcast["url"], broadcast["image_url"], broadcast["id"])
        conn.execute("UPDATE broadcasts SET recipients = ? WHERE id = ?", (count, broadcast["id"]))
        started.append(broadcast["id"])
    for row in conn.all("SELECT id FROM broadcasts WHERE status = 'sending'"):
        pending = conn.scalar("SELECT COUNT(*) AS n FROM notifications WHERE broadcast_id = ? AND status = 'pending'", (row["id"],))
        if not pending:
            conn.execute("UPDATE broadcasts SET status = 'done', finished_at = ? WHERE id = ? AND status = 'sending'",
                         (utcnow(), row["id"]))
    return started


def broadcast_stats(conn: Conn, broadcast_id: int) -> dict[str, int]:
    rows = conn.all("SELECT status, COUNT(*) AS n FROM notifications WHERE broadcast_id = ? GROUP BY status", (broadcast_id,))
    stats = {"pending": 0, "sent": 0, "failed": 0, "skipped": 0}
    stats.update({row["status"]: int(row["n"]) for row in rows})
    return stats


# --- sender ------------------------------------------------------------------------------

def acquire_lease(conn: Conn, name: str, seconds: int) -> bool:
    now = now_dt()
    conn.execute("DELETE FROM worker_locks WHERE name = ? AND expires_at < ?", (name, iso(now)))
    conn.execute("INSERT INTO worker_locks (name, owner, expires_at) VALUES (?, ?, ?) ON CONFLICT (name) DO NOTHING",
                 (name, WORKER_ID, iso(now + timedelta(seconds=seconds))))
    row = conn.one("SELECT owner FROM worker_locks WHERE name = ?", (name,))
    if row and row["owner"] == WORKER_ID:
        conn.execute("UPDATE worker_locks SET expires_at = ? WHERE name = ?", (iso(now + timedelta(seconds=seconds)), name))
        return True
    return False


class Sender:
    def __init__(self, db: Database, telegram: TelegramApi, rate_per_second: float = 20.0,
                 sleep: Any = anyio.sleep) -> None:
        self.db = db
        self.telegram = telegram
        self.interval = 1.0 / max(1.0, min(rate_per_second, 28.0))
        self.sleep = sleep

    async def send_batch(self, limit: int = 100) -> dict[str, int]:
        rows = await self.db.run(lambda c: c.all(
            "SELECT n.id, n.user_id, n.title, n.body, n.url, n.image_url, n.attempts, u.telegram_id FROM notifications n "
            "JOIN users u ON u.id = n.user_id WHERE n.status = 'pending' AND n.next_attempt_at <= ? "
            "ORDER BY n.id LIMIT ?", (utcnow(), limit)))
        result = {"sent": 0, "failed": 0, "skipped": 0, "retry": 0}
        for row in rows:
            outcome, pause = await self._send_one(row)
            result[outcome] += 1
            await self.sleep(max(self.interval, pause))
        return result

    async def _send_one(self, row: dict[str, Any]) -> tuple[str, float]:
        text, markup = render_message(row["title"], row["body"], row["url"])
        try:
            if row["image_url"] and row["image_url"].startswith("https://") and len(text) <= 1024:
                await self.telegram.send_photo(row["telegram_id"], row["image_url"], text, reply_markup=markup)
            else:
                await self.telegram.send_message(row["telegram_id"], text, reply_markup=markup)
        except TelegramError as error:
            if error.is_rate_limited:
                wait = error.retry_after or 5.0
                await self.db.run(lambda c: c.execute(
                    "UPDATE notifications SET next_attempt_at = ? WHERE id = ?",
                    (iso(now_dt() + timedelta(seconds=wait)), row["id"])))
                return "retry", wait
            if error.is_blocked:
                def blocked(conn: Conn) -> None:
                    conn.execute("UPDATE notifications SET status = 'skipped', last_error = ? WHERE id = ?",
                                 ("user blocked the bot", row["id"]))
                    conn.execute("UPDATE users SET bot_blocked = 1 WHERE id = ?", (row["user_id"],))
                await self.db.run(blocked)
                return "skipped", 0.0
            attempts = row["attempts"] + 1
            status = "failed" if attempts >= MAX_ATTEMPTS else "pending"
            delay = min(3600, 30 * 2 ** attempts)
            await self.db.run(lambda c: c.execute(
                "UPDATE notifications SET status = ?, attempts = ?, last_error = ?, next_attempt_at = ? WHERE id = ?",
                (status, attempts, str(error)[:300], iso(now_dt() + timedelta(seconds=delay)), row["id"])))
            return ("failed" if status == "failed" else "retry"), 0.0
        await self.db.run(lambda c: c.execute(
            "UPDATE notifications SET status = 'sent', sent_at = ?, attempts = attempts + 1, last_error = NULL WHERE id = ?",
            (utcnow(), row["id"])))
        return "sent", 0.0


class GroupSender(Sender):
    """Same pacing and retry rules as Sender, for group announcements; a group that removed the bot is deactivated."""

    async def send_batch(self, limit: int = 50) -> dict[str, int]:
        rows = await self.db.run(lambda c: c.all(
            "SELECT n.* FROM group_notifications n JOIN group_chats g ON g.chat_id = n.chat_id "
            "WHERE n.status = 'pending' AND n.next_attempt_at <= ? AND g.is_active = 1 ORDER BY n.id LIMIT ?",
            (utcnow(), limit)))
        result = {"sent": 0, "failed": 0, "skipped": 0, "retry": 0}
        for row in rows:
            outcome, pause = await self._send_group(row)
            result[outcome] += 1
            await self.sleep(max(self.interval, pause))
        return result

    async def _send_group(self, row: dict[str, Any]) -> tuple[str, float]:
        text, markup = render_message(row["title"], row["body"], row["url"])
        try:
            if row["image_url"] and row["image_url"].startswith("https://") and len(text) <= 1024:
                await self.telegram.send_photo(row["chat_id"], row["image_url"], text, reply_markup=markup)
            else:
                await self.telegram.send_message(row["chat_id"], text, reply_markup=markup)
        except TelegramError as error:
            if error.is_rate_limited:
                wait = error.retry_after or 5.0
                await self.db.run(lambda c: c.execute("UPDATE group_notifications SET next_attempt_at = ? WHERE id = ?",
                                                      (iso(now_dt() + timedelta(seconds=wait)), row["id"])))
                return "retry", wait
            gone_words = ("rights", "upgraded to a supergroup", "kicked", "not a member", "chat not found")
            if error.is_blocked or any(word in error.description.lower() for word in gone_words):
                def gone(conn: Conn) -> None:  # kicked, chat deleted, no rights to write: stop announcing there
                    conn.execute("UPDATE group_notifications SET status = 'skipped', last_error = ? WHERE id = ?",
                                 (str(error)[:300], row["id"]))
                    conn.execute("UPDATE group_chats SET is_active = 0, updated_at = ? WHERE chat_id = ?",
                                 (utcnow(), row["chat_id"]))
                await self.db.run(gone)
                return "skipped", 0.0
            attempts = row["attempts"] + 1
            status = "failed" if attempts >= MAX_ATTEMPTS else "pending"
            await self.db.run(lambda c: c.execute(
                "UPDATE group_notifications SET status = ?, attempts = ?, last_error = ?, next_attempt_at = ? WHERE id = ?",
                (status, attempts, str(error)[:300], iso(now_dt() + timedelta(seconds=min(3600, 30 * 2 ** attempts))),
                 row["id"])))
            return ("failed" if status == "failed" else "retry"), 0.0
        await self.db.run(lambda c: c.execute(
            "UPDATE group_notifications SET status = 'sent', sent_at = ?, attempts = attempts + 1 WHERE id = ?",
            (utcnow(), row["id"])))
        return "sent", 0.0


async def worker_loop(db: Database, content: ContentService, telegram: TelegramApi | None, poll_seconds: int,
                      rate_per_second: float) -> None:  # pragma: no cover - long-running loop; parts are tested
    sender = Sender(db, telegram, rate_per_second) if telegram else None
    group_sender = GroupSender(db, telegram, rate_per_second) if telegram else None
    last_poll = 0.0
    while True:
        try:
            if await db.run(lambda c: acquire_lease(c, "notifications", 90)):
                if anyio.current_time() - last_poll >= poll_seconds:
                    started = utcnow()
                    result = await detect_new_content(db, content)
                    await db.run(lambda c: misc.record_sync_run(c, "notify-detect", "schedule", not result.get("error"),
                                                                str(result), started))
                    last_poll = anyio.current_time()
                await db.run(start_due_broadcasts)
                if sender:
                    await sender.send_batch()
                if group_sender:
                    await group_sender.send_batch()
        except Exception:  # noqa: BLE001 - keep the worker alive, log the failure
            log.exception("Notification worker iteration failed")
        await anyio.sleep(2)
