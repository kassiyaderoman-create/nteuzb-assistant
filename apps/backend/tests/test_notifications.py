"""Notification engine: new-content detection, dedup, preferences and rate-limited sending."""

from __future__ import annotations

from datetime import date
from typing import Any

import anyio
import pytest

from apps.backend.app.db import Database
from apps.backend.app.security.telegram_auth import TelegramIdentity
from apps.backend.app.repositories import users as users_repo
from apps.backend.app.services import notifications as notify
from shared.telegram_api import TelegramError

pytestmark = pytest.mark.anyio


class FakeContent:
    def __init__(self) -> None:
        self.news_items: list[dict[str, Any]] = []
        self.promo_items: list[dict[str, Any]] = []

    async def news(self) -> list[dict[str, Any]]:
        return self.news_items

    async def promocodes(self) -> list[dict[str, Any]]:
        return self.promo_items


def news(item_id: str, category: str = "community") -> dict[str, Any]:
    return {"id": item_id, "title": f"News {item_id}", "description": "desc", "category": category,
            "date": date.today().isoformat(), "url": "https://nteuzb.netlify.app/yangiliklar.html", "image": None}


class FakeTelegram:
    def __init__(self, failures: dict[int, TelegramError] | None = None) -> None:
        self.sent: list[tuple[int, str]] = []
        self.failures = failures or {}

    async def send_message(self, chat_id: int, text: str, **extra: Any) -> dict[str, Any]:
        if chat_id in self.failures:
            raise self.failures[chat_id]
        self.sent.append((chat_id, text))
        return {"message_id": 1}

    send_photo = None  # not used in these tests


@pytest.fixture
def db() -> Database:
    database = Database("sqlite:///:memory:")
    database.migrate()
    yield database
    database.close()


async def add_bot_user(db: Database, telegram_id: int, **prefs: bool) -> int:
    def work(conn):  # noqa: ANN001, ANN202
        user, _ = users_repo.upsert_telegram_user(conn, TelegramIdentity(telegram_id, None, "U", None, "uz", 0), "bot")
        if prefs:
            users_repo.update_preferences(conn, user["id"], prefs)
        return user["id"]
    return await db.run(work)


async def test_first_run_is_silent_then_new_items_notify(db: Database) -> None:
    content = FakeContent()
    content.news_items = [news("old1"), news("old2")]
    await add_bot_user(db, 1)
    first = await notify.detect_new_content(db, content)
    assert first == {"queued": 0, "new_items": 0}, "existing archive is not broadcast on deploy"
    content.news_items.append(news("fresh"))
    content.promo_items = [{"code": "NEW1", "status": "active", "expiry": None, "source_url": "https://t.me/nteuzb/1"}]
    second = await notify.detect_new_content(db, content)
    assert second["queued"] == 2 and second["new_items"] == 2
    third = await notify.detect_new_content(db, content)
    assert third["queued"] == 0, "dedup: nothing is queued twice"


async def test_preferences_choose_recipients(db: Database) -> None:
    content = FakeContent()
    await notify.detect_new_content(db, content)  # initialise
    everything = await add_bot_user(db, 10)
    no_news = await add_bot_user(db, 11, news=False)
    no_updates = await add_bot_user(db, 12, updates=False)
    await db.run(lambda c: c.execute("UPDATE users SET is_blocked = 1 WHERE id = ?", (everything,)))
    content.news_items = [news("n1"), news("u1", "update")]
    await notify.detect_new_content(db, content)
    rows = await db.run(lambda c: c.all("SELECT user_id, dedup_key FROM notifications ORDER BY user_id, dedup_key"))
    pairs = {(row["user_id"], row["dedup_key"]) for row in rows}
    assert (no_news, "news:n1") not in pairs and (no_news, "news:u1") in pairs
    assert (no_updates, "news:n1") in pairs and (no_updates, "news:u1") not in pairs
    assert not any(user == everything for user, _ in pairs), "blocked users get nothing"


async def test_sender_handles_success_rate_limits_blocks_and_failures(db: Database) -> None:
    ok_user, limited_user, blocked_user, broken_user = [await add_bot_user(db, tid) for tid in (21, 22, 23, 24)]
    await db.run(lambda c: notify.enqueue(c, "all", "broadcast", "broadcast:test", "Salom <script>", "Matn", "https://x.example/"))
    telegram = FakeTelegram({
        22: TelegramError("sendMessage", 429, "Too Many Requests", retry_after=3),
        23: TelegramError("sendMessage", 403, "Forbidden: bot was blocked by the user"),
        24: TelegramError("sendMessage", 500, "Internal Server Error"),
    })
    pauses: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        pauses.append(seconds)

    sender = notify.Sender(db, telegram, rate_per_second=20, sleep=fake_sleep)
    result = await sender.send_batch()
    assert result == {"sent": 1, "failed": 0, "skipped": 1, "retry": 2}
    assert telegram.sent[0][0] == 21 and "&lt;script&gt;" in telegram.sent[0][1]
    assert max(pauses) == 3 and min(pauses) == pytest.approx(0.05), "paced at 20/s and honours retry_after"
    states = {row["user_id"]: row for row in await db.run(lambda c: c.all("SELECT user_id, status, attempts FROM notifications"))}
    assert states[ok_user]["status"] == "sent"
    assert states[blocked_user]["status"] == "skipped"
    assert await db.run(lambda c: c.scalar("SELECT bot_blocked FROM users WHERE id = ?", (blocked_user,))) == 1
    assert states[broken_user]["status"] == "pending" and states[broken_user]["attempts"] == 1
    assert states[limited_user]["status"] == "pending" and states[limited_user]["attempts"] == 0
    # nothing is due right now (backoff), so a second batch sends nothing and never re-sends user 21
    assert (await sender.send_batch())["sent"] == 0 and len(telegram.sent) == 1
    # after MAX_ATTEMPTS the message is marked failed
    await db.run(lambda c: c.execute("UPDATE notifications SET attempts = ?, next_attempt_at = '2000-01-01' WHERE user_id = ?",
                                     (notify.MAX_ATTEMPTS - 1, broken_user)))
    await sender.send_batch()
    assert await db.run(lambda c: c.scalar("SELECT status FROM notifications WHERE user_id = ?", (broken_user,))) == "failed"


async def test_broadcast_lifecycle_and_cancel(db: Database) -> None:
    await add_bot_user(db, 31)

    def create(conn, status="scheduled"):  # noqa: ANN001, ANN202
        return conn.one("INSERT INTO broadcasts (title, body, audience, status, scheduled_at, created_by, created_at) "
                        "VALUES ('T', 'B', 'all', ?, '2000-01-01T00:00:00.000000Z', 'test', '2000-01-01') RETURNING id",
                        (status,))["id"]
    broadcast_id = await db.run(create)
    future = await db.run(lambda c: c.one(
        "INSERT INTO broadcasts (title, body, audience, status, scheduled_at, created_by, created_at) "
        "VALUES ('Later', 'B', 'all', 'scheduled', '2999-01-01T00:00:00.000000Z', 'test', '2000-01-01') RETURNING id")["id"])
    assert await db.run(notify.start_due_broadcasts) == [broadcast_id], "future broadcasts wait for their time"
    assert await db.run(lambda c: notify.broadcast_stats(c, broadcast_id)) == {"pending": 1, "sent": 0, "failed": 0, "skipped": 0}
    await notify.Sender(db, FakeTelegram(), sleep=lambda s: _noop()).send_batch()
    await db.run(notify.start_due_broadcasts)
    assert await db.run(lambda c: c.scalar("SELECT status FROM broadcasts WHERE id = ?", (broadcast_id,))) == "done"
    assert await db.run(lambda c: c.scalar("SELECT status FROM broadcasts WHERE id = ?", (future,))) == "scheduled"


async def _noop() -> None:
    return None


async def test_worker_lease_allows_one_sender(db: Database, monkeypatch) -> None:  # noqa: ANN001
    assert await db.run(lambda c: notify.acquire_lease(c, "notifications", 60))
    monkeypatch.setattr(notify, "WORKER_ID", "other-host:1")
    assert not await db.run(lambda c: notify.acquire_lease(c, "notifications", 60))


async def add_group(db: Database, chat_id: int, promos: bool = True, news_on: bool = True) -> None:
    await db.run(lambda c: c.execute(
        "INSERT INTO group_chats (chat_id, title, chat_type, is_active, announce_promos, announce_news, created_at, updated_at) "
        "VALUES (?, 'G', 'supergroup', 1, ?, ?, '2026-01-01', '2026-01-01')", (chat_id, int(promos), int(news_on))))


async def test_groups_get_new_promos_and_news_once_and_removed_groups_stop(db: Database) -> None:
    content = FakeContent()
    await notify.detect_new_content(db, content)  # initialise
    await add_group(db, -1001)
    await add_group(db, -1002, news_on=False)
    content.news_items = [news("g1")]
    content.promo_items = [{"code": "GRP1", "status": "active", "expiry": None, "source_url": "https://t.me/nteuzb/9"}]
    await notify.detect_new_content(db, content)
    await notify.detect_new_content(db, content)
    rows = await db.run(lambda c: c.all("SELECT chat_id, dedup_key FROM group_notifications ORDER BY chat_id, dedup_key"))
    assert {(r["chat_id"], r["dedup_key"]) for r in rows} == {(-1001, "news:g1"), (-1001, "promo:GRP1"), (-1002, "promo:GRP1")}
    telegram = FakeTelegram({-1002: TelegramError("sendMessage", 403, "Forbidden: bot was kicked from the supergroup chat")})
    result = await notify.GroupSender(db, telegram, 28, sleep=lambda _: anyio.sleep(0)).send_batch()
    assert result["sent"] == 2 and result["skipped"] == 1
    assert any("GRP1" in text for chat, text in telegram.sent if chat == -1001)
    active = await db.run(lambda c: c.scalar("SELECT is_active FROM group_chats WHERE chat_id = -1002"))
    assert active == 0, "a group that removed the bot is not messaged again"
