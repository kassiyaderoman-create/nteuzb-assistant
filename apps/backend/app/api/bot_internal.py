"""Bot-only endpoints (BOT_INTERNAL_SECRET): group chats and the in-chat admin menu.

/internal/v1/groups            — the bot reports groups it was added to / removed from.
/internal/v1/admin/bot-action  — /admin menu actions for a Telegram account linked to an admin (see admin_telegram):
                                 stats, add a promo code, preview and send a broadcast. Every action re-checks the link
                                 (password change or deactivation revokes it) and the role's permission, and is audited.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from ..db import Conn, utcnow
from ..repositories import misc
from ..services import notifications as notify
from ..web import ApiError, client_ip, json_response, parse_body, rate_limit, require_bot, state
from .admin import PERMISSIONS, ROLE_LABELS, ROLE_LEVEL, _since
from .admin_telegram import _link_is_valid

CODE_RE = re.compile(r"^[A-Za-z0-9_-]{3,40}$")


class GroupReport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    chat_id: int
    chat_type: Literal["group", "supergroup", "channel"]
    title: str | None = Field(default=None, max_length=256)
    active: bool = True
    added_by: int | None = None


class BotAdminAction(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    telegram_id: int = Field(gt=0)
    action: Literal["menu", "promo_create", "broadcast_preview", "broadcast_send"]
    code: str | None = Field(default=None, max_length=40)
    url: str | None = Field(default=None, max_length=2048)
    expiry: str | None = Field(default=None, max_length=10)
    text: str | None = Field(default=None, max_length=3000)


async def report_group(request: Request) -> Response:
    require_bot(request)
    body = await parse_body(request, GroupReport)
    if body.chat_id >= 0:
        raise ApiError(422, "validation_error", "Guruh identifikatori manfiy bo‘lishi kerak.")

    def work(conn: Conn) -> dict[str, Any]:
        now = utcnow()
        existing = conn.one("SELECT * FROM group_chats WHERE chat_id = ?", (body.chat_id,))
        if existing is None:
            conn.execute("INSERT INTO group_chats (chat_id, title, chat_type, is_active, added_by, created_at, updated_at) "
                         "VALUES (?, ?, ?, ?, ?, ?, ?)", (body.chat_id, body.title, body.chat_type, int(body.active),
                                                         body.added_by, now, now))
        else:
            conn.execute("UPDATE group_chats SET title = COALESCE(?, title), chat_type = ?, is_active = ?, updated_at = ? "
                         "WHERE chat_id = ?", (body.title, body.chat_type, int(body.active), now, body.chat_id))
        return conn.one("SELECT * FROM group_chats WHERE chat_id = ?", (body.chat_id,)) or {}

    return json_response(await state(request).db.run(work))


async def _admin_for(request: Request, telegram_id: int, permission: str) -> dict[str, Any]:
    app = state(request)

    def load(conn: Conn) -> dict[str, Any] | None:
        link = conn.one("SELECT * FROM admin_telegram_links WHERE telegram_id = ?", (telegram_id,))
        if link is None:
            return None
        account = conn.one("SELECT * FROM admin_users WHERE id = ?", (link["admin_user_id"],)) \
            if link["admin_user_id"] is not None else None
        return {"link": link, "account": account}

    found = await app.db.run(load)
    valid, role = _link_is_valid(request, found["link"], found["account"]) if found else (False, "unknown")
    if not found or not valid:
        raise ApiError(404, "not_linked", "Telegram hisobingiz admin sifatida ulanmagan.")
    if ROLE_LEVEL.get(role, 0) < PERMISSIONS[permission]:
        raise ApiError(403, "forbidden", "Bu amal uchun huquqingiz yetarli emas.")
    return {"actor": found["link"]["actor"], "role": role}


def _stats(conn: Conn) -> dict[str, int]:
    count = lambda sql, params=(): int(conn.scalar(sql, params) or 0)  # noqa: E731
    return {
        "users": count("SELECT COUNT(*) AS n FROM users"),
        "new_7d": count("SELECT COUNT(*) AS n FROM users WHERE created_at >= ?", (_since(7),)),
        "active_7d": count("SELECT COUNT(*) AS n FROM users WHERE last_seen_at >= ?", (_since(7),)),
        "bot_users": count("SELECT COUNT(*) AS n FROM users WHERE last_bot_at IS NOT NULL AND bot_blocked = 0"),
        "groups": count("SELECT COUNT(*) AS n FROM group_chats WHERE is_active = 1"),
        "feedback_new": count("SELECT COUNT(*) AS n FROM feedback WHERE status = 'new'"),
        "notifications_pending": count("SELECT COUNT(*) AS n FROM notifications WHERE status = 'pending'"),
    }


def _split_message(text: str) -> tuple[str, str]:
    lines = text.strip().splitlines()
    title = lines[0].strip()[:120] if lines else ""
    return title, "\n".join(lines[1:]).strip()


async def bot_admin_action(request: Request) -> Response:
    require_bot(request)
    app = state(request)
    body = await parse_body(request, BotAdminAction)
    rate_limit(request, "bot-admin", 60, 60, key=str(body.telegram_id))
    ip = client_ip(request)

    if body.action == "menu":
        admin = await _admin_for(request, body.telegram_id, "dashboard.view")
        stats = await app.db.run(_stats)
        promos = [item for item in await app.content.promocodes() if item["status"] == "active"]
        return json_response({**admin, "role_label": ROLE_LABELS[admin["role"]], "stats": {**stats, "promos_active": len(promos)},
                              "can": {"content": ROLE_LEVEL[admin["role"]] >= PERMISSIONS["content.manage"],
                                      "broadcast": ROLE_LEVEL[admin["role"]] >= PERMISSIONS["broadcast.manage"]}})

    if body.action == "promo_create":
        admin = await _admin_for(request, body.telegram_id, "content.manage")
        code = (body.code or "").strip()
        if not CODE_RE.match(code):
            raise ApiError(422, "validation_error", "Kod 3–40 ta lotin harf, raqam, - yoki _ bo‘lishi kerak.")
        if not (body.url or "").startswith("https://"):
            raise ApiError(422, "validation_error", "Manba havolasi https:// bilan boshlanishi kerak.")
        expiry = (body.expiry or "").strip()
        if expiry:
            try:
                day = date.fromisoformat(expiry)
            except ValueError:
                raise ApiError(422, "validation_error", "Sana YYYY-MM-DD ko‘rinishida bo‘lishi kerak.") from None
            if not date.today() - timedelta(days=1) <= day <= date.today() + timedelta(days=730):
                raise ApiError(422, "validation_error", "Sana bugundan oldin yoki juda uzoqda.")
        existing = {item["code"].upper() for item in await app.content.promocodes()}
        if code.upper() in existing:
            raise ApiError(409, "duplicate", "Bu promokod allaqachon bor.")
        fields = {"title": code, "url": body.url or ""}
        if expiry:
            fields["expiry"] = expiry
        result = await app.writer.save("promos", fields)
        app.content.invalidate("promocodes")
        await app.db.run(lambda c: misc.audit(c, admin["actor"], admin["role"], "content.create", "promos", result.get("id"),
                                              {"title": code, "via": "telegram"}, ip))
        queued = 0
        if app.settings.enable_workers:  # announce right away instead of waiting for the next poll
            queued = (await notify.detect_new_content(app.db, app.content)).get("queued", 0)
        return json_response({"ok": True, "code": code, "id": result.get("id"), "queued": queued}, 201)

    admin = await _admin_for(request, body.telegram_id, "broadcast.manage")
    title, rest = _split_message(body.text or "")
    if not title:
        raise ApiError(422, "validation_error", "Xabar matnini yozing.")
    if body.action == "broadcast_preview":
        recipients = await app.db.run(lambda c: notify.count_recipients(c, "all"))
        return json_response({"title": title, "body": rest, "recipients": recipients})

    def create(conn: Conn) -> dict[str, Any]:
        now = utcnow()
        row = conn.one("INSERT INTO broadcasts (title, body, url, image_url, audience, status, created_by, created_at, "
                       "scheduled_at, confirmed_at, confirmed_by) VALUES (?, ?, NULL, NULL, 'all', 'scheduled', ?, ?, ?, ?, ?) "
                       "RETURNING *", (title, rest, admin["actor"], now, now, now, admin["actor"]))
        misc.audit(conn, admin["actor"], admin["role"], "broadcast.confirm", "broadcast", str(row["id"]),
                   {"audience": "all", "via": "telegram"}, ip)
        return {"id": row["id"], "recipients": notify.count_recipients(conn, "all")}

    return json_response({"ok": True, **(await app.db.run(create))}, 201)


routes = [
    Route("/internal/v1/groups", report_group, methods=["POST"]),
    Route("/internal/v1/admin/bot-action", bot_admin_action, methods=["POST"]),
]
