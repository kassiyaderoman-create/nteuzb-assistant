"""The bot's client for the NTEUZB API (public content + internal user endpoints)."""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import quote, urlencode

from shared.http import AsyncHttp, HttpError


class BackendError(Exception):
    def __init__(self, status: int, code: str = "error", message: str = "") -> None:
        super().__init__(message or code)
        self.status, self.code, self.message = status, code, message


class Backend:
    def __init__(self, base_url: str, internal_secret: str, http: Any = None) -> None:
        self.base = base_url.rstrip("/")
        self.secret = internal_secret
        self.http = http or AsyncHttp(timeout=12.0)

    async def _call(self, method: str, path: str, *, params: dict[str, Any] | None = None, body: Any = None,
                    internal: bool = False) -> Any:
        url = self.base + path + ("?" + urlencode({k: v for k, v in params.items() if v not in (None, "")}) if params else "")
        headers = {"accept": "application/json"}
        if internal:
            headers["x-bot-secret"] = self.secret
        payload = None
        if body is not None:
            headers["content-type"] = "application/json"
            payload = json.dumps(body, ensure_ascii=False).encode()
        try:
            response = await self.http.request(method, url, headers=headers, body=payload)
        except HttpError:
            raise BackendError(0, "unreachable") from None
        try:
            data = response.json()
        except ValueError:
            raise BackendError(response.status, "bad_response") from None
        if response.status >= 400:
            error = (data or {}).get("error") or {}
            raise BackendError(response.status, error.get("code", "error"), error.get("message", ""))
        return data

    # content
    async def news(self, page: int = 1, category: str | None = None, q: str | None = None) -> Any:
        return await self._call("GET", "/api/v1/news", params={"page": page, "per_page": 5, "category": category, "q": q})

    async def news_item(self, news_id: str) -> Any:
        return await self._call("GET", "/api/v1/news/" + quote(news_id, safe=""))

    async def promocodes(self, status: str = "active") -> Any:
        return await self._call("GET", "/api/v1/promocodes", params={"status": status})

    async def characters(self, page: int = 1, q: str | None = None, rank: str | None = None, per_page: int = 8) -> Any:
        return await self._call("GET", "/api/v1/characters", params={"page": page, "per_page": per_page, "q": q, "rank": rank, "sort": "name"})

    async def character(self, character_id: str) -> Any:
        return await self._call("GET", "/api/v1/characters/" + quote(character_id, safe=""))

    async def arcs(self, page: int = 1, q: str | None = None, rank: str | None = None, per_page: int = 8) -> Any:
        return await self._call("GET", "/api/v1/arcs", params={"page": page, "per_page": per_page, "q": q, "rank": rank, "sort": "name"})

    async def arc(self, arc_id: str) -> Any:
        return await self._call("GET", "/api/v1/arcs/" + quote(arc_id, safe=""))

    async def guides(self, page: int = 1, category: str | None = None, q: str | None = None) -> Any:
        return await self._call("GET", "/api/v1/guides", params={"page": page, "per_page": 6, "category": category, "q": q})

    async def guide(self, guide_id: str) -> Any:
        return await self._call("GET", "/api/v1/guides/" + quote(guide_id, safe=""))

    async def videos(self, page: int = 1, q: str | None = None) -> Any:
        return await self._call("GET", "/api/v1/videos", params={"page": page, "per_page": 6, "q": q})

    async def admin_link(self, telegram_id: int, *, username: str | None = None, password: str | None = None,
                         action: str = "login") -> Any:
        body: dict[str, Any] = {"telegram_id": telegram_id, "action": action}
        if password:
            body["password"] = password
        if username:
            body["username"] = username
        return await self._call("POST", "/internal/v1/admin/telegram-login", body=body, internal=True)

    async def report_group(self, chat: dict[str, Any], active: bool, added_by: int | None = None) -> Any:
        body = {"chat_id": chat["id"], "chat_type": chat.get("type", "group"), "title": (chat.get("title") or "")[:256] or None,
                "active": active}
        if added_by:
            body["added_by"] = added_by
        return await self._call("POST", "/internal/v1/groups", body=body, internal=True)

    async def admin_action(self, telegram_id: int, action: str, **fields: Any) -> Any:
        body = {"telegram_id": telegram_id, "action": action, **{k: v for k, v in fields.items() if v not in (None, "")}}
        return await self._call("POST", "/internal/v1/admin/bot-action", body=body, internal=True)

    async def search(self, q: str, limit: int = 5) -> Any:
        return await self._call("GET", "/api/v1/search", params={"q": q, "limit": limit})

    async def game(self) -> Any:
        return await self._call("GET", "/api/v1/game/version")

    # users (internal, authenticated with BOT_INTERNAL_SECRET)
    async def upsert_user(self, user: dict[str, Any]) -> Any:
        fields = {key: user.get(key) for key in ("username", "first_name", "last_name", "language_code")}
        return await self._call("POST", "/internal/v1/users/upsert", body={"telegram_id": user["id"], **fields}, internal=True)

    async def profile(self, telegram_id: int) -> Any:
        return await self._call("GET", f"/internal/v1/users/{telegram_id}", internal=True)

    async def preferences(self, telegram_id: int, changes: dict[str, bool] | None = None) -> Any:
        if changes:
            return await self._call("PATCH", f"/internal/v1/users/{telegram_id}/preferences", body=changes, internal=True)
        return await self._call("GET", f"/internal/v1/users/{telegram_id}/preferences", internal=True)

    async def favorites(self, telegram_id: int, item_type: str | None = None) -> Any:
        return await self._call("GET", f"/internal/v1/users/{telegram_id}/favorites", params={"type": item_type}, internal=True)

    async def add_favorite(self, telegram_id: int, item_type: str, item_id: str, title: str) -> Any:
        return await self._call("POST", f"/internal/v1/users/{telegram_id}/favorites",
                                body={"item_type": item_type, "item_id": item_id, "title": title[:200]}, internal=True)

    async def remove_favorite(self, telegram_id: int, item_type: str, item_id: str) -> Any:
        return await self._call("DELETE", f"/internal/v1/users/{telegram_id}/favorites",
                                body={"item_type": item_type, "item_id": item_id, "title": "-"}, internal=True)

    async def feedback(self, telegram_id: int, message: str, category: str = "other") -> Any:
        return await self._call("POST", f"/internal/v1/users/{telegram_id}/feedback",
                                body={"message": message, "category": category}, internal=True)

    async def event(self, telegram_id: int, kind: str, item_type: str | None = None, item_id: str | None = None) -> None:
        try:
            await self._call("POST", f"/internal/v1/users/{telegram_id}/events",
                             body={"kind": kind, "item_type": item_type, "item_id": item_id}, internal=True)
        except BackendError:
            pass  # analytics must never break a user action

    async def mark_bot_blocked(self, telegram_id: int) -> None:
        try:
            await self._call("POST", f"/internal/v1/users/{telegram_id}/bot-blocked", internal=True)
        except BackendError:
            pass
