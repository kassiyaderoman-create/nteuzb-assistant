"""Minimal in-process ASGI client (Starlette's TestClient needs httpx, which this
environment cannot install). Speaks HTTP/1.1 ASGI semantics directly."""

from __future__ import annotations

import json as jsonlib
from dataclasses import dataclass, field
from http.cookies import SimpleCookie
from typing import Any
from urllib.parse import urlencode


@dataclass
class Result:
    status: int
    headers: dict[str, str]
    body: bytes
    set_cookies: list[str] = field(default_factory=list)

    def json(self) -> Any:
        return jsonlib.loads(self.body)

    @property
    def text(self) -> str:
        return self.body.decode()


class AsgiClient:
    def __init__(self, app: Any, base: str = "http://testserver", client_ip: str = "203.0.113.10") -> None:
        self.app = app
        self.base = base
        self.cookies: dict[str, str] = {}
        self.client_ip = client_ip

    async def request(self, method: str, path: str, *, json: Any = None, body: bytes | None = None,
                      headers: dict[str, str] | None = None, params: dict[str, Any] | None = None) -> Result:
        if params:
            path += ("&" if "?" in path else "?") + urlencode(params)
        raw_path, _, query = path.partition("?")
        header_map = {"host": "testserver", **{k.lower(): v for k, v in (headers or {}).items()}}
        if json is not None:
            body = jsonlib.dumps(json).encode()
            header_map.setdefault("content-type", "application/json")
        body = body or b""
        if body:
            header_map["content-length"] = str(len(body))
        if self.cookies:
            header_map["cookie"] = "; ".join(f"{k}={v}" for k, v in self.cookies.items())
        scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method, "scheme": "http",
                 "path": raw_path, "raw_path": raw_path.encode(), "query_string": query.encode(), "root_path": "",
                 "headers": [(k.encode(), v.encode()) for k, v in header_map.items()],
                 "client": (self.client_ip, 50000), "server": ("testserver", 80)}
        sent = False

        async def receive() -> dict[str, Any]:
            nonlocal sent
            if not sent:
                sent = True
                return {"type": "http.request", "body": body, "more_body": False}
            return {"type": "http.disconnect"}

        status, response_headers, chunks, cookies = 0, {}, [], []

        async def send(message: dict[str, Any]) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                for key, value in message["headers"]:
                    name, text = key.decode().lower(), value.decode()
                    if name == "set-cookie":
                        cookies.append(text)
                    response_headers[name] = text
            elif message["type"] == "http.response.body":
                chunks.append(message.get("body", b""))

        await self.app(scope, receive, send)
        for raw in cookies:
            parsed = SimpleCookie()
            parsed.load(raw)
            for name, morsel in parsed.items():
                if morsel["max-age"] == "0" or not morsel.value or morsel.value == '""':
                    self.cookies.pop(name, None)
                else:
                    self.cookies[name] = morsel.value
        return Result(status, response_headers, b"".join(chunks), cookies)

    async def get(self, path: str, **kwargs: Any) -> Result:
        return await self.request("GET", path, **kwargs)

    async def post(self, path: str, **kwargs: Any) -> Result:
        return await self.request("POST", path, **kwargs)

    async def patch(self, path: str, **kwargs: Any) -> Result:
        return await self.request("PATCH", path, **kwargs)

    async def put(self, path: str, **kwargs: Any) -> Result:
        return await self.request("PUT", path, **kwargs)

    async def delete(self, path: str, **kwargs: Any) -> Result:
        return await self.request("DELETE", path, **kwargs)
