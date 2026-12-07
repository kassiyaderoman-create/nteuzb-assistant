"""Telegram Mini App initData validation.

Implements https://core.telegram.org/bots/webapps#validating-data-received-via-the-mini-app
- data-check-string: every received field except `hash`, as key=value, sorted by key, joined by \n
- secret_key = HMAC_SHA256(key="WebAppData", msg=bot_token)
- hash must equal hex(HMAC_SHA256(key=secret_key, msg=data_check_string))
auth_date is required and must be recent. The client-side initDataUnsafe is never trusted.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from urllib.parse import parse_qsl


class InitDataError(ValueError):
    """initData is missing, malformed, forged or expired."""


@dataclass(frozen=True)
class TelegramIdentity:
    telegram_id: int
    username: str | None
    first_name: str | None
    last_name: str | None
    language_code: str | None
    auth_date: int


def _text(value: object, limit: int) -> str | None:
    return value[:limit] if isinstance(value, str) and value else None


def validate_init_data(init_data: str, bot_token: str, *, max_age_seconds: int = 86400,
                       now: float | None = None) -> TelegramIdentity:
    if not bot_token:
        raise InitDataError("bot token not configured")
    if not isinstance(init_data, str) or not init_data or len(init_data) > 8192:
        raise InitDataError("initData missing or too long")
    try:
        pairs = parse_qsl(init_data, keep_blank_values=True, strict_parsing=True)
    except ValueError:
        raise InitDataError("initData is not a query string") from None
    fields: dict[str, str] = {}
    for key, value in pairs:
        if key in fields:
            raise InitDataError("duplicate field")
        fields[key] = value
    received = fields.pop("hash", "")
    if len(received) != 64:
        raise InitDataError("hash missing")
    check_string = "\n".join(f"{key}={fields[key]}" for key in sorted(fields))
    secret_key = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    expected = hmac.new(secret_key, check_string.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, received.lower()):
        raise InitDataError("signature mismatch")

    try:
        auth_date = int(fields.get("auth_date", ""))
    except ValueError:
        raise InitDataError("auth_date missing") from None
    current = time.time() if now is None else now
    if auth_date > current + 60:
        raise InitDataError("auth_date in the future")
    if current - auth_date > max_age_seconds:
        raise InitDataError("initData expired")

    try:
        user = json.loads(fields.get("user", ""))
    except ValueError:
        raise InitDataError("user field missing") from None
    if not isinstance(user, dict) or not isinstance(user.get("id"), int) or user["id"] <= 0 or user.get("is_bot"):
        raise InitDataError("invalid user")
    return TelegramIdentity(
        telegram_id=user["id"],
        username=_text(user.get("username"), 64),
        first_name=_text(user.get("first_name"), 128),
        last_name=_text(user.get("last_name"), 128),
        language_code=_text(user.get("language_code"), 16),
        auth_date=auth_date,
    )


def sign_init_data(fields: dict[str, str], bot_token: str) -> str:
    """Build a correctly signed initData string. Used by tests and local tooling only."""
    from urllib.parse import urlencode

    check_string = "\n".join(f"{key}={fields[key]}" for key in sorted(fields))
    secret_key = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    digest = hmac.new(secret_key, check_string.encode(), hashlib.sha256).hexdigest()
    return urlencode({**fields, "hash": digest})
