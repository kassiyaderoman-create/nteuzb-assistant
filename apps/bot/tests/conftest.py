from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

import pytest

from apps.backend.tests.asgi_client import AsgiClient
from apps.backend.tests.conftest import anyio_backend, app, site_url  # noqa: F401 - re-exported fixtures
from apps.bot.backend import Backend
from apps.bot.handlers import BotApp
from shared.http import HttpResponse
from shared.telegram_api import TelegramError


class AsgiHttp:
    """shared.http.AsyncHttp-compatible adapter that calls the backend ASGI app in-process."""

    def __init__(self, app: Any) -> None:
        self.client = AsgiClient(app, client_ip="10.0.0.2")

    async def request(self, method: str, url: str, *, headers=None, body=None, timeout=None) -> HttpResponse:  # noqa: ANN001
        parts = urlsplit(url)
        result = await self.client.request(method, parts.path + (f"?{parts.query}" if parts.query else ""),
                                           body=body, headers=dict(headers or {}))
        return HttpResponse(result.status, result.body, result.headers)


class FakeTelegram:
    """Records every Bot API call; can simulate edit failures and blocked users."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.blocked: set[int] = set()
        self.next_id = 100

    async def _record(self, method: str, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("chat_id") in self.blocked:
            raise TelegramError(method, 403, "Forbidden: bot was blocked by the user")
        for row in (payload.get("reply_markup") or {}).get("inline_keyboard", []):
            for button in row:
                assert "callback_data" not in button or len(button["callback_data"].encode()) <= 64
        self.calls.append((method, payload))
        self.next_id += 1
        return {"message_id": self.next_id}

    async def send_message(self, chat_id: int, text: str, **extra: Any) -> Any:
        assert len(text) <= 4096
        return await self._record("sendMessage", {"chat_id": chat_id, "text": text, **extra})

    async def send_photo(self, chat_id: int, photo: str, caption: str, **extra: Any) -> Any:
        assert len(caption) <= 1024
        return await self._record("sendPhoto", {"chat_id": chat_id, "photo": photo, "caption": caption, **extra})

    async def edit_message_text(self, chat_id: int, message_id: int, text: str, **extra: Any) -> Any:
        return await self._record("editMessageText", {"chat_id": chat_id, "message_id": message_id, "text": text, **extra})

    async def delete_message(self, chat_id: int, message_id: int) -> Any:
        return await self._record("deleteMessage", {"chat_id": chat_id, "message_id": message_id})

    async def answer_inline_query(self, inline_query_id: str, results: list[dict[str, Any]], **extra: Any) -> Any:
        assert len(results) <= 50
        for result in results:
            assert len(result["id"].encode()) <= 64 and result["input_message_content"]["message_text"]
            assert result.get("thumbnail_url", "https://").startswith("https://")
            for row in (result.get("reply_markup") or {}).get("inline_keyboard", []):
                assert all(button.get("url", "https://").startswith("https://") for button in row)
        return await self._record("answerInlineQuery", {"inline_query_id": inline_query_id, "results": results, **extra})

    async def answer_callback_query(self, callback_query_id: str, text: str | None = None, show_alert: bool = False) -> Any:
        return await self._record("answerCallbackQuery", {"callback_query_id": callback_query_id, "text": text,
                                                          "show_alert": show_alert})

    def last(self, method: str | None = None) -> dict[str, Any]:
        return next(payload for name, payload in reversed(self.calls) if method is None or name == method)

    def last_screen(self) -> dict[str, Any]:
        return next(payload for name, payload in reversed(self.calls) if name != "answerCallbackQuery")

    def buttons(self, payload: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        payload = payload or self.last_screen()
        return [button for row in (payload.get("reply_markup") or {}).get("inline_keyboard", []) for button in row]


@pytest.fixture
def telegram() -> FakeTelegram:
    return FakeTelegram()


@pytest.fixture
def bot(app, telegram) -> BotApp:  # noqa: ANN001
    backend = Backend("http://testserver", app.state.nteuzb.settings.bot_internal_secret, http=AsgiHttp(app))
    return BotApp(telegram, backend, mini_app_url="https://miniapp.example", site_url="https://nteuzb.netlify.app")


_ids = iter(range(1, 10**6))


def message(text: str, user_id: int = 9001, first_name: str = "Dilnoza") -> dict[str, Any]:
    return {"update_id": next(_ids), "message": {"message_id": next(_ids), "text": text,
                                                 "from": {"id": user_id, "first_name": first_name, "is_bot": False, "language_code": "uz"},
                                                 "chat": {"id": user_id, "type": "private"}}}


def inline(query: str, user_id: int = 9001) -> dict[str, Any]:
    return {"update_id": next(_ids), "inline_query": {"id": str(next(_ids)), "query": query, "offset": "",
                                                      "from": {"id": user_id, "first_name": "Dilnoza", "is_bot": False}}}


def callback(data: str, user_id: int = 9001, message_id: int = 55) -> dict[str, Any]:
    return {"update_id": next(_ids), "callback_query": {"id": str(next(_ids)), "data": data,
                                                        "from": {"id": user_id, "first_name": "Dilnoza", "is_bot": False},
                                                        "message": {"message_id": message_id, "chat": {"id": user_id, "type": "private"}}}}
