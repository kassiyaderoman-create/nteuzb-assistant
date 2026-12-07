"""Small async HTTP client on the standard library.

Requests run in a worker thread (anyio.to_thread) so they never block the event
loop. Every call has a timeout and a response size cap. The transport is a
plain function so tests can replace it.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping

import anyio

MAX_RESPONSE_BYTES = 8 * 1024 * 1024


@dataclass
class HttpResponse:
    status: int
    body: bytes
    headers: Mapping[str, str] = field(default_factory=dict)

    def json(self) -> Any:
        return json.loads(self.body.decode("utf-8"))

    @property
    def text(self) -> str:
        return self.body.decode("utf-8", errors="replace")


class HttpError(Exception):
    """Network failure, timeout or oversized response (not an HTTP status)."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:  # pragma: no cover - trivial
        return None


_opener = urllib.request.build_opener(_NoRedirect)

Transport = Callable[[str, str, Mapping[str, str], bytes | None, float], HttpResponse]


def urllib_transport(method: str, url: str, headers: Mapping[str, str], body: bytes | None, timeout: float) -> HttpResponse:
    if not url.startswith(("https://", "http://")):
        raise HttpError("Unsupported URL scheme")
    request = urllib.request.Request(url, data=body, method=method, headers=dict(headers))
    try:
        with _opener.open(request, timeout=timeout) as response:
            data = response.read(MAX_RESPONSE_BYTES + 1)
            status, response_headers = response.status, dict(response.headers.items())
    except urllib.error.HTTPError as error:
        data = error.read(MAX_RESPONSE_BYTES + 1)
        status, response_headers = error.code, dict(error.headers.items()) if error.headers else {}
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise HttpError(f"{method} {url.split('?')[0]} failed: {type(error).__name__}") from None
    if len(data) > MAX_RESPONSE_BYTES:
        raise HttpError("Response too large")
    return HttpResponse(status, data, {k.lower(): v for k, v in response_headers.items()})


class AsyncHttp:
    def __init__(self, transport: Transport = urllib_transport, timeout: float = 10.0) -> None:
        self._transport = transport
        self._timeout = timeout

    async def request(self, method: str, url: str, *, headers: Mapping[str, str] | None = None,
                      body: bytes | None = None, timeout: float | None = None) -> HttpResponse:
        merged = {"user-agent": "NTEUZB-Assistant/1.0", **(headers or {})}
        return await anyio.to_thread.run_sync(
            self._transport, method, url, merged, body, timeout or self._timeout, abandon_on_cancel=True
        )

    async def get(self, url: str, **kwargs: Any) -> HttpResponse:
        return await self.request("GET", url, **kwargs)

    async def post_json(self, url: str, payload: Any, *, headers: Mapping[str, str] | None = None,
                        timeout: float | None = None) -> HttpResponse:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        return await self.request("POST", url, headers={"content-type": "application/json", **(headers or {})},
                                  body=body, timeout=timeout)
