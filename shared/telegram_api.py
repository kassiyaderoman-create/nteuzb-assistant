"""Minimal Telegram Bot API client (https://core.telegram.org/bots/api).

Used by the bot and by the backend notification dispatcher. Errors are
classified so callers can respect rate limits (429 retry_after) and stop
messaging users who blocked the bot (403).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from shared.http import AsyncHttp, HttpError

TOKEN_PATTERN = re.compile(r"^\d{5,20}:[A-Za-z0-9_-]{30,64}$")


@dataclass
class TelegramError(Exception):
    method: str
    status: int
    description: str
    retry_after: float | None = None

    @property
    def is_blocked(self) -> bool:
        """The user blocked the bot, deleted the account or never started it."""
        return self.status == 403 or "chat not found" in self.description.lower()

    @property
    def is_rate_limited(self) -> bool:
        return self.status == 429

    @property
    def is_not_modified(self) -> bool:
        return "message is not modified" in self.description.lower()

    def __str__(self) -> str:  # never includes the token
        return f"Telegram {self.method} failed ({self.status}): {self.description[:200]}"


class TelegramApi:
    def __init__(self, token: str, http: AsyncHttp | None = None, base_url: str = "https://api.telegram.org") -> None:
        if not TOKEN_PATTERN.match(token or ""):
            raise ValueError("BOT_TOKEN format is invalid")
        self._token = token
        self._http = http or AsyncHttp(timeout=15.0)
        self._base = base_url.rstrip("/")

    async def call(self, method: str, payload: dict[str, Any] | None = None, *, timeout: float | None = None) -> Any:
        url = f"{self._base}/bot{self._token}/{method}"
        try:
            response = await self._http.post_json(url, {k: v for k, v in (payload or {}).items() if v is not None},
                                                   timeout=timeout)
        except HttpError as error:
            raise TelegramError(method, 0, str(error).replace(self._token, "<token>")) from None
        try:
            data = response.json()
        except ValueError:
            raise TelegramError(method, response.status, "Invalid JSON from Telegram") from None
        if not data.get("ok"):
            retry = (data.get("parameters") or {}).get("retry_after")
            raise TelegramError(method, int(data.get("error_code") or response.status),
                                str(data.get("description") or "Unknown error"),
                                float(retry) if retry is not None else None)
        return data.get("result")

    # Convenience wrappers -------------------------------------------------
    async def send_message(self, chat_id: int, text: str, **extra: Any) -> Any:
        return await self.call("sendMessage", {"chat_id": chat_id, "text": text, "parse_mode": "HTML",
                                               "link_preview_options": {"is_disabled": True}, **extra})

    async def send_photo(self, chat_id: int, photo: str, caption: str, **extra: Any) -> Any:
        return await self.call("sendPhoto", {"chat_id": chat_id, "photo": photo, "caption": caption,
                                             "parse_mode": "HTML", **extra})

    async def edit_message_text(self, chat_id: int, message_id: int, text: str, **extra: Any) -> Any:
        return await self.call("editMessageText", {"chat_id": chat_id, "message_id": message_id, "text": text,
                                                   "parse_mode": "HTML", "link_preview_options": {"is_disabled": True},
                                                   **extra})

    async def delete_message(self, chat_id: int, message_id: int) -> Any:
        return await self.call("deleteMessage", {"chat_id": chat_id, "message_id": message_id})

    async def answer_inline_query(self, inline_query_id: str, results: list[dict[str, Any]], **extra: Any) -> Any:
        return await self.call("answerInlineQuery", {"inline_query_id": inline_query_id, "results": results, **extra})

    async def answer_callback_query(self, callback_query_id: str, text: str | None = None, show_alert: bool = False) -> Any:
        return await self.call("answerCallbackQuery", {"callback_query_id": callback_query_id, "text": text,
                                                       "show_alert": show_alert})
