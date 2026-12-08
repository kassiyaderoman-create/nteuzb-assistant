"""Run the bot: `python -m apps.bot.main` from the repository root.

BOT_MODE=polling  (local development) — long polling with getUpdates.
BOT_MODE=webhook  (production)        — HTTPS endpoint POST /telegram/webhook,
                   verified with X-Telegram-Bot-Api-Secret-Token (WEBHOOK_SECRET).
"""

from __future__ import annotations

import hmac
import logging
from collections import deque
from typing import Any

import anyio
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from shared.telegram_api import TelegramApi, TelegramError
from .backend import Backend
from .config import BotSettings, load_bot_settings
from .handlers import COMMANDS, GROUP_COMMAND_MENU, BotApp

log = logging.getLogger("nteuzb.bot")
ALLOWED_UPDATES = ["message", "callback_query", "inline_query", "my_chat_member"]


class Dispatcher:
    """Runs handlers concurrently (bounded) and ignores duplicate update_ids."""

    def __init__(self, bot: BotApp, concurrency: int = 32) -> None:
        self.bot = bot
        self.limit = anyio.Semaphore(concurrency)
        self.seen: deque[int] = deque(maxlen=5000)
        self.seen_set: set[int] = set()

    def is_duplicate(self, update_id: int) -> bool:
        if update_id in self.seen_set:
            return True
        if len(self.seen) == self.seen.maxlen:
            self.seen_set.discard(self.seen[0])
        self.seen.append(update_id)
        self.seen_set.add(update_id)
        return False

    async def run_one(self, update: dict[str, Any]) -> None:
        async with self.limit:
            await self.bot.handle_update(update)


BOT_DESCRIPTION = ("Salom, men Akane Rin! 👋 Neverness to Everness o‘yinchilari uchun o‘zbekcha yordamchi: yangiliklar, tasdiqlangan promokodlar, "
                   "personajlar, Arc katalogi, qo‘llanmalar va videolar. Yangi promokod chiqsa, birinchi bo‘lib xabar olasiz.\n\n"
                   "Boshlash uchun «Start» tugmasini bosing.")
BOT_SHORT_DESCRIPTION = "Akane Rin — NTE o‘zbekcha yordamchi: yangiliklar, promokodlar, personajlar va qo‘llanmalar."


async def configure(telegram: TelegramApi, settings: BotSettings) -> None:
    await telegram.call("setMyCommands", {"commands": [{"command": c, "description": d} for c, d in COMMANDS],
                                          "language_code": "uz"})
    await telegram.call("setMyCommands", {"commands": [{"command": c, "description": d} for c, d in COMMANDS]})
    await telegram.call("setMyCommands", {"commands": [{"command": c, "description": d} for c, d in GROUP_COMMAND_MENU],
                                          "scope": {"type": "all_group_chats"}})
    if settings.mini_app_url:
        await telegram.call("setChatMenuButton", {"menu_button": {"type": "web_app", "text": "Mini App",
                                                                  "web_app": {"url": settings.mini_app_url}}})
    # Text shown in an empty chat before /start, and on the bot's profile. Cosmetic: never block startup on it.
    for method, payload in (("setMyDescription", {"description": BOT_DESCRIPTION}),
                            ("setMyShortDescription", {"short_description": BOT_SHORT_DESCRIPTION})):
        try:
            await telegram.call(method, payload)
        except TelegramError as error:
            log.warning("%s failed: %s", method, error)


async def run_polling(settings: BotSettings) -> None:
    telegram = TelegramApi(settings.token)
    bot = BotApp(telegram, Backend(settings.api_base_url, settings.internal_secret), settings.mini_app_url, settings.site_url,
                 settings.username)
    dispatcher = Dispatcher(bot)
    await telegram.call("deleteWebhook", {"drop_pending_updates": False})
    await configure(telegram, settings)
    me = await telegram.call("getMe")
    log.info("Polling as @%s", me.get("username"))
    offset = 0
    async with anyio.create_task_group() as group:
        while True:
            try:
                updates = await telegram.call("getUpdates", {"offset": offset, "timeout": 30,
                                                             "allowed_updates": ALLOWED_UPDATES}, timeout=40)
            except TelegramError as error:
                log.warning("getUpdates failed: %s", error)
                await anyio.sleep(error.retry_after or 3)
                continue
            for update in updates:
                offset = max(offset, update["update_id"] + 1)
                if not dispatcher.is_duplicate(update["update_id"]):
                    group.start_soon(dispatcher.run_one, update)


def create_webhook_app(settings: BotSettings, bot: BotApp | None = None, telegram: TelegramApi | None = None,
                       register: bool = True) -> Starlette:
    telegram = telegram or TelegramApi(settings.token)
    bot = bot or BotApp(telegram, Backend(settings.api_base_url, settings.internal_secret), settings.mini_app_url,
                        settings.site_url, settings.username)
    dispatcher = Dispatcher(bot)
    group_holder: dict[str, Any] = {}

    async def webhook(request: Request) -> Response:
        provided = request.headers.get("x-telegram-bot-api-secret-token", "")
        if not hmac.compare_digest(provided.encode(), settings.webhook_secret.encode()):
            return JSONResponse({"ok": False}, status_code=401)
        try:
            update = await request.json()
            update_id = int(update["update_id"])
        except (ValueError, KeyError, TypeError):
            return JSONResponse({"ok": False}, status_code=400)
        if not dispatcher.is_duplicate(update_id):
            group_holder["group"].start_soon(dispatcher.run_one, update)  # answer Telegram quickly
        return JSONResponse({"ok": True})

    async def health(request: Request) -> Response:
        return JSONResponse({"status": "ok", "mode": "webhook"})

    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def lifespan(app: Starlette):  # noqa: ANN202
        if register:
            await telegram.call("setWebhook", {"url": settings.webhook_url, "secret_token": settings.webhook_secret,
                                               "allowed_updates": ALLOWED_UPDATES, "max_connections": 40})
            await configure(telegram, settings)
        async with anyio.create_task_group() as group:
            group_holder["group"] = group
            yield
            group.cancel_scope.cancel()

    return Starlette(routes=[Route("/telegram/webhook", webhook, methods=["POST"]), Route("/health", health)],
                     lifespan=lifespan, max_body_size=256 * 1024)


def main() -> None:  # pragma: no cover - process entry point
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    settings = load_bot_settings()
    if settings.mode == "webhook":
        import uvicorn

        uvicorn.run(create_webhook_app(settings), host="0.0.0.0", port=settings.port, proxy_headers=True)
    else:
        anyio.run(run_polling, settings)


if __name__ == "__main__":
    main()
