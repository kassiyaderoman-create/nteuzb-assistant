"""Signed server-to-server writes into the website's Blobs store.

The website validates every record with the same rules as its own /admin form,
so both admin panels produce identical records. No content is stored locally.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

from shared.http import AsyncHttp, HttpError
from .signing import sign

KINDS = {
    "news": "Yangilik", "promos": "Promokod", "videos": "Videoqo‘llanma", "missions": "Missiya videosi",
    "links": "Jamoa havolasi", "profiles": "Personaj yoki Arc profili", "banners": "Banner yoki tadbir",
}
SYNC_JOBS = {"news": "Yangiliklar", "catalog": "Personaj va Arc katalogi", "catalog-facts": "Katalog tafsilotlari"}


class ContentWriteError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


class ContentWriter:
    def __init__(self, site_url: str, secret: str, http: AsyncHttp | None = None) -> None:
        self.site_url = site_url.rstrip("/")
        self.secret = secret
        self.http = http or AsyncHttp(timeout=20.0)

    @property
    def enabled(self) -> bool:
        return len(self.secret) >= 32

    async def _send(self, method: str, path: str, payload: Any | None = None, timeout: float | None = None) -> Any:
        if not self.enabled:
            raise ContentWriteError(503, "content_writes_disabled", "CONTENT_API_SECRET sozlanmagan.")
        url = f"{self.site_url}/api/content/v1/{path}"
        body = json.dumps(payload, ensure_ascii=False).encode() if payload is not None else b""
        headers = {**sign(self.secret, method, url, body), "accept": "application/json"}
        if payload is not None:
            headers["content-type"] = "application/json"
        try:
            response = await self.http.request(method, url, headers=headers, body=body or None, timeout=timeout)
        except HttpError:
            raise ContentWriteError(502, "site_unreachable", "Saytga ulanib bo‘lmadi. Keyinroq qayta urinib ko‘ring.") from None
        try:
            data = response.json()
        except ValueError:
            raise ContentWriteError(502, "bad_site_response", "Sayt kutilmagan javob qaytardi.") from None
        if response.status >= 400 and response.status != 409:
            error = (data or {}).get("error") or {}
            raise ContentWriteError(response.status if response.status < 500 else 502,
                                    error.get("code", "site_error"), error.get("message", "Sayt so‘rovni rad etdi."))
        return data

    async def list(self, kind: str) -> list[dict[str, Any]]:
        return (await self._send("GET", f"admin/records?kind={kind}"))["items"]

    async def save(self, kind: str, fields: dict[str, str], record_id: str | None = None) -> dict[str, Any]:
        payload = {"action": "save", "kind": kind, "id": record_id or str(uuid.uuid4()),
                   "mode": "update" if record_id else "create", "fields": fields}
        return await self._send("POST", "admin/records", payload)

    async def delete(self, kind: str, record_id: str) -> dict[str, Any]:
        return await self._send("POST", "admin/records", {"action": "delete", "kind": kind, "id": record_id})

    async def discovery(self) -> list[dict[str, Any]]:
        return (await self._send("GET", "admin/discovery"))["items"]

    async def status(self) -> dict[str, Any]:
        return await self._send("GET", "admin/status")

    async def run_sync(self, job: str) -> dict[str, Any]:
        return await self._send("POST", "admin/sync", {"job": job}, timeout=60.0)
