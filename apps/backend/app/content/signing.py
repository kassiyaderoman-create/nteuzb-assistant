"""HMAC request signing shared with the website worker (verifyContentSignature)."""

from __future__ import annotations

import hashlib
import hmac
import time
from urllib.parse import urlsplit


def sign(secret: str, method: str, url: str, body: bytes = b"", timestamp_ms: int | None = None) -> dict[str, str]:
    parts = urlsplit(url)
    path = parts.path + (f"?{parts.query}" if parts.query else "")
    stamp = str(timestamp_ms if timestamp_ms is not None else int(time.time() * 1000))
    message = f"{method}\n{path}\n{stamp}\n{hashlib.sha256(body).hexdigest()}"
    signature = hmac.new(secret.encode(), message.encode(), hashlib.sha256).hexdigest()
    return {"x-content-timestamp": stamp, "x-content-signature": signature}
