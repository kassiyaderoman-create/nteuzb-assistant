"""Bot settings from environment variables (validated at startup)."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

from apps.backend.app.config import ConfigError, _load_dotenv, _looks_placeholder


@dataclass(frozen=True)
class BotSettings:
    token: str
    api_base_url: str
    internal_secret: str
    mini_app_url: str
    site_url: str
    mode: str
    webhook_url: str
    webhook_secret: str
    port: int
    username: str = "NTEUZB_assistant_bot"


def load_bot_settings(env: dict[str, str] | None = None) -> BotSettings:
    if env is None:
        env = {**_load_dotenv(Path(os.environ.get("ENV_FILE", ".env"))), **os.environ}
    get = lambda key, default="": (env.get(key) or default).strip()  # noqa: E731
    problems = []
    token = get("BOT_TOKEN")
    if not re.fullmatch(r"\d{5,20}:[A-Za-z0-9_-]{30,64}", token):
        problems.append("BOT_TOKEN is missing or invalid (get it from @BotFather)")
    secret = get("BOT_INTERNAL_SECRET")
    if len(secret) < 32 or _looks_placeholder(secret):
        problems.append("BOT_INTERNAL_SECRET must be a random value of at least 32 characters (same as the API)")
    mode = get("BOT_MODE", "polling")
    if mode not in ("polling", "webhook"):
        problems.append("BOT_MODE must be polling or webhook")
    webhook_url, webhook_secret = get("WEBHOOK_URL"), get("WEBHOOK_SECRET")
    if mode == "webhook":
        if not webhook_url.startswith("https://"):
            problems.append("WEBHOOK_URL must be an https:// URL in webhook mode")
        if not re.fullmatch(r"[A-Za-z0-9_-]{32,256}", webhook_secret):
            problems.append("WEBHOOK_SECRET must be 32-256 characters of A-Z, a-z, 0-9, _ or -")
    mini_app = get("MINI_APP_URL").rstrip("/")
    if mini_app and not mini_app.startswith("https://"):
        mini_app = ""  # Telegram only opens https Mini Apps; the button is hidden until configured
    if problems:
        raise ConfigError("Bot configuration is not safe to start:\n- " + "\n- ".join(problems))
    return BotSettings(token=token, api_base_url=get("API_BASE_URL", "http://127.0.0.1:8000").rstrip("/"),
                       internal_secret=secret, mini_app_url=mini_app,
                       site_url=get("SITE_URL", "https://nteuzb.kassiyaderoman.workers.dev").rstrip("/"), mode=mode,
                       webhook_url=webhook_url, webhook_secret=webhook_secret, port=int(get("BOT_PORT", "8081")),
                       username=get("BOT_USERNAME", "NTEUZB_assistant_bot").lstrip("@"))
