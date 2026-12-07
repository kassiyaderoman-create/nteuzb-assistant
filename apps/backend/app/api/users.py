"""Mini App login, user self-service and the bot's internal endpoints.

/api/v1/users/me/*  — identity from the Bearer token only (no client-sent IDs).
/internal/v1/*      — bot process only, authenticated with BOT_INTERNAL_SECRET.
                      The bot vouches for the Telegram user from the update it
                      received from Telegram over its own authenticated channel.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from ..db import Conn
from ..repositories import favorites as favorites_repo
from ..repositories import misc
from ..repositories import users as users_repo
from ..security.telegram_auth import InitDataError, TelegramIdentity, validate_init_data
from ..security.tokens import issue_access_token
from ..web import ApiError, json_response, parse_body, query_choice, rate_limit, require_bot, require_user, state

ItemType = Literal["news", "character", "arc", "guide", "video"]
ItemId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_.:-]{1,100}$")]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class TelegramLogin(Strict):
    init_data: str = Field(min_length=10, max_length=8192)


class PreferencesPatch(Strict):
    news: bool | None = None
    promocodes: bool | None = None
    updates: bool | None = None
    announcements: bool | None = None


class FavoriteCreate(Strict):
    item_type: ItemType
    item_id: ItemId
    title: str = Field(min_length=1, max_length=200)


class FeedbackCreate(Strict):
    category: Literal["bug", "suggestion", "content", "other"] = "other"
    message: str = Field(min_length=5, max_length=2000)


class EventCreate(Strict):
    kind: Literal["open_section", "view_item", "copy_code", "open_link", "search"]
    item_type: Annotated[str, StringConstraints(pattern=r"^[a-z_]{1,30}$")] | None = None
    item_id: ItemId | None = None


class ProfilePatch(Strict):
    """Profile data is owned by Telegram; the user may only refresh it from a fresh initData."""
    init_data: str = Field(min_length=10, max_length=8192)


class BotUser(Strict):
    telegram_id: int = Field(gt=0, lt=10**15)
    username: str | None = Field(default=None, max_length=64)
    first_name: str | None = Field(default=None, max_length=128)
    last_name: str | None = Field(default=None, max_length=128)
    language_code: str | None = Field(default=None, max_length=16)


def _identity(request: Request, init_data: str) -> TelegramIdentity:
    settings = state(request).settings
    if not settings.bot_token:
        raise ApiError(503, "auth_unavailable", "Telegram orqali kirish hozircha sozlanmagan.")
    try:
        return validate_init_data(init_data, settings.bot_token, max_age_seconds=settings.init_data_max_age)
    except InitDataError:
        raise ApiError(401, "invalid_init_data", "Telegram ma’lumotlari tasdiqlanmadi. Mini Appni bot orqali qayta oching.") from None


async def telegram_login(request: Request) -> Response:
    rate_limit(request, "login", 20, 60)
    body = await parse_body(request, TelegramLogin)
    identity = _identity(request, body.init_data)
    app = state(request)
    user, is_new = await app.db.run(lambda c: users_repo.upsert_telegram_user(c, identity, "miniapp"))
    if user["is_blocked"]:
        raise ApiError(403, "account_blocked", "Hisobingiz administrator tomonidan cheklangan.")
    token, expires = issue_access_token(app.settings.secret_key, user["id"], user["telegram_id"], app.settings.access_token_minutes)
    return json_response({"access_token": token, "token_type": "Bearer", "expires_at": expires, "is_new": is_new,
                          "user": users_repo.public_profile(user)})


# --- /users/me ---------------------------------------------------------------

async def me(request: Request) -> Response:
    current, user = await require_user(request)
    if request.method == "DELETE":
        await state(request).db.run(lambda c: users_repo.delete_user(c, current.id))
        return json_response({"deleted": True})
    if request.method == "PATCH":
        body = await parse_body(request, ProfilePatch)
        identity = _identity(request, body.init_data)
        if identity.telegram_id != current.telegram_id:
            raise ApiError(403, "forbidden", "Boshqa foydalanuvchi ma’lumotini o‘zgartirib bo‘lmaydi.")
        user, _ = await state(request).db.run(lambda c: users_repo.upsert_telegram_user(c, identity, "miniapp"))
    prefs = await state(request).db.run(lambda c: users_repo.get_preferences(c, current.id))
    favorites_count = await state(request).db.run(
        lambda c: c.scalar("SELECT COUNT(*) AS n FROM favorites WHERE user_id = ?", (current.id,)))
    return json_response({**users_repo.public_profile(user), "preferences": prefs, "favorites_count": favorites_count})


async def preferences(request: Request) -> Response:
    current, _ = await require_user(request)
    db = state(request).db
    if request.method == "GET":
        return json_response(await db.run(lambda c: users_repo.get_preferences(c, current.id)))
    body = await parse_body(request, PreferencesPatch)
    changes = body.model_dump(exclude_none=True)
    if not changes:
        raise ApiError(422, "validation_error", "Kamida bitta sozlamani yuboring.")
    return json_response(await db.run(lambda c: users_repo.update_preferences(c, current.id, changes)))


def _add_favorite(user_id: int, body: FavoriteCreate):  # noqa: ANN202
    def work(conn: Conn):  # noqa: ANN202
        try:
            return favorites_repo.add_favorite(conn, user_id, body.item_type, body.item_id, body.title)
        except OverflowError:
            raise ApiError(409, "favorites_limit", "Sevimlilar soni chegaraga yetdi (500 ta).") from None
    return work


async def favorites(request: Request) -> Response:
    current, _ = await require_user(request)
    db = state(request).db
    if request.method == "GET":
        item_type = query_choice(request, "type", set(favorites_repo.ITEM_TYPES))
        items = await db.run(lambda c: favorites_repo.list_favorites(c, current.id, item_type))
        return json_response({"items": items, "types": favorites_repo.ITEM_TYPES})
    rate_limit(request, "favorite-write", 60, 60, key=str(current.id))
    body = await parse_body(request, FavoriteCreate)
    row, created = await db.run(_add_favorite(current.id, body))
    if created:
        await db.run(lambda c: misc.record_event(c, current.id, "miniapp", "favorite_add", body.item_type, body.item_id))
    return json_response(row, 201 if created else 200)


async def delete_favorite(request: Request) -> Response:
    current, _ = await require_user(request)
    favorite_id = request.path_params["id"]
    removed = await state(request).db.run(lambda c: favorites_repo.remove_favorite(c, current.id, favorite_id))
    if not removed:  # same answer whether it does not exist or belongs to someone else
        raise ApiError(404, "not_found", "Sevimli topilmadi.")
    return json_response({"deleted": True})


async def my_notifications(request: Request) -> Response:
    current, _ = await require_user(request)
    rows = await state(request).db.run(lambda c: c.all(
        "SELECT id, kind, title, body, url, status, created_at, sent_at FROM notifications WHERE user_id = ? "
        "ORDER BY created_at DESC, id DESC LIMIT 50", (current.id,)))
    return json_response({"items": rows})


async def _create_feedback(request: Request, user_id: int, source: str, body: FeedbackCreate) -> Response:
    since = (datetime.now(timezone.utc) - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    db = state(request).db

    def work(conn: Conn):  # noqa: ANN202
        if misc.recent_feedback_count(conn, user_id, since) >= 5:
            raise ApiError(429, "rate_limited", "Bir soatda 5 tadan ortiq xabar yuborib bo‘lmaydi.")
        return misc.create_feedback(conn, user_id, source, body.category, body.message)

    return json_response(await db.run(work), 201)


async def feedback(request: Request) -> Response:
    current, _ = await require_user(request)
    return await _create_feedback(request, current.id, "miniapp", await parse_body(request, FeedbackCreate))


async def events(request: Request) -> Response:
    current, _ = await require_user(request)
    rate_limit(request, "events", 60, 60, key=str(current.id))
    body = await parse_body(request, EventCreate)
    await state(request).db.run(lambda c: misc.record_event(c, current.id, "miniapp", body.kind, body.item_type, body.item_id))
    return json_response({"ok": True}, 202)


# --- internal (bot) ----------------------------------------------------------------

async def _bot_user(request: Request) -> dict:  # noqa: ANN001
    require_bot(request)
    telegram_id = request.path_params["telegram_id"]
    user = await state(request).db.run(lambda c: users_repo.get_by_telegram(c, telegram_id))
    if user is None:
        raise ApiError(404, "user_not_found", "Foydalanuvchi ro‘yxatdan o‘tmagan.")
    return user


async def bot_upsert(request: Request) -> Response:
    require_bot(request)
    body = await parse_body(request, BotUser)
    identity = TelegramIdentity(body.telegram_id, body.username, body.first_name, body.last_name, body.language_code, 0)
    user, is_new = await state(request).db.run(lambda c: users_repo.upsert_telegram_user(c, identity, "bot"))
    return json_response({"user": users_repo.public_profile(user), "is_new": is_new, "is_blocked": bool(user["is_blocked"])})


async def bot_preferences(request: Request) -> Response:
    user = await _bot_user(request)
    db = state(request).db
    if request.method == "GET":
        return json_response(await db.run(lambda c: users_repo.get_preferences(c, user["id"])))
    changes = (await parse_body(request, PreferencesPatch)).model_dump(exclude_none=True)
    return json_response(await db.run(lambda c: users_repo.update_preferences(c, user["id"], changes)))


async def bot_favorites(request: Request) -> Response:
    user = await _bot_user(request)
    db = state(request).db
    if request.method == "GET":
        item_type = query_choice(request, "type", set(favorites_repo.ITEM_TYPES))
        return json_response({"items": await db.run(lambda c: favorites_repo.list_favorites(c, user["id"], item_type))})
    body = await parse_body(request, FavoriteCreate)
    if request.method == "DELETE":
        removed = await db.run(lambda c: favorites_repo.remove_by_item(c, user["id"], body.item_type, body.item_id))
        return json_response({"deleted": removed})
    row, created = await db.run(_add_favorite(user["id"], body))
    if created:
        await db.run(lambda c: misc.record_event(c, user["id"], "bot", "favorite_add", body.item_type, body.item_id))
    return json_response({**row, "created": created}, 201 if created else 200)


async def bot_feedback(request: Request) -> Response:
    user = await _bot_user(request)
    return await _create_feedback(request, user["id"], "bot", await parse_body(request, FeedbackCreate))


async def bot_event(request: Request) -> Response:
    user = await _bot_user(request)
    body = await parse_body(request, EventCreate)
    await state(request).db.run(lambda c: misc.record_event(c, user["id"], "bot", body.kind, body.item_type, body.item_id))
    return json_response({"ok": True}, 202)


async def bot_blocked(request: Request) -> Response:
    user = await _bot_user(request)
    await state(request).db.run(lambda c: c.execute("UPDATE users SET bot_blocked = 1 WHERE id = ?", (user["id"],)))
    return json_response({"ok": True})


async def bot_profile(request: Request) -> Response:
    user = await _bot_user(request)
    db = state(request).db
    prefs = await db.run(lambda c: users_repo.get_preferences(c, user["id"]))
    count = await db.run(lambda c: c.scalar("SELECT COUNT(*) AS n FROM favorites WHERE user_id = ?", (user["id"],)))
    return json_response({**users_repo.public_profile(user), "is_blocked": bool(user["is_blocked"]),
                          "preferences": prefs, "favorites_count": count})


routes = [
    Route("/api/v1/auth/telegram", telegram_login, methods=["POST"]),
    Route("/api/v1/users/me", me, methods=["GET", "PATCH", "DELETE"]),
    Route("/api/v1/users/me/preferences", preferences, methods=["GET", "PATCH"]),
    Route("/api/v1/users/me/favorites", favorites, methods=["GET", "POST"]),
    Route("/api/v1/users/me/favorites/{id:int}", delete_favorite, methods=["DELETE"]),
    Route("/api/v1/users/me/notifications", my_notifications, methods=["GET"]),
    Route("/api/v1/users/me/events", events, methods=["POST"]),
    Route("/api/v1/feedback", feedback, methods=["POST"]),
    Route("/internal/v1/users/upsert", bot_upsert, methods=["POST"]),
    Route("/internal/v1/users/{telegram_id:int}", bot_profile, methods=["GET"]),
    Route("/internal/v1/users/{telegram_id:int}/preferences", bot_preferences, methods=["GET", "PATCH"]),
    Route("/internal/v1/users/{telegram_id:int}/favorites", bot_favorites, methods=["GET", "POST", "DELETE"]),
    Route("/internal/v1/users/{telegram_id:int}/feedback", bot_feedback, methods=["POST"]),
    Route("/internal/v1/users/{telegram_id:int}/events", bot_event, methods=["POST"]),
    Route("/internal/v1/users/{telegram_id:int}/bot-blocked", bot_blocked, methods=["POST"]),
]
