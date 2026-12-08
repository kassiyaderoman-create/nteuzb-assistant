"""Settings loaded from environment variables, validated at startup.

The process refuses to start when a required secret is missing, too short or
still a placeholder. This applies in development too: the bot-to-API secret and
token-signing key are always required.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

PLACEHOLDER_HINTS = ("change", "example", "placeholder", "your_", "your-", "xxxx", "secret_here", "password")


class ConfigError(RuntimeError):
    pass


def _load_dotenv(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        else:
            value = re.split(r"\s+#", value, maxsplit=1)[0].strip()  # inline comment after whitespace
        values[key.strip()] = value
    return values


def _looks_placeholder(value: str) -> bool:
    lowered = value.lower()
    return any(hint in lowered for hint in PLACEHOLDER_HINTS) or len(set(value)) < 6


def _csv(value: str) -> list[str]:
    return [item.strip() for item in value.split(",") if item.strip()]


@dataclass(frozen=True)
class Settings:
    environment: str
    database_url: str
    secret_key: str
    bot_internal_secret: str
    bot_token: str
    bot_username: str
    mini_app_url: str
    site_url: str
    content_api_secret: str
    admin_password: str
    cors_origins: list[str]
    trust_proxy_headers: bool
    access_token_minutes: int
    init_data_max_age: int
    admin_session_hours: int
    enable_workers: bool
    content_poll_seconds: int
    notify_rate_per_second: float
    log_level: str
    public_base_url: str
    extra: dict[str, str] = field(default_factory=dict)

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @property
    def admin_login_enabled(self) -> bool:
        return bool(self.admin_password)

    @property
    def content_writes_enabled(self) -> bool:
        return bool(self.content_api_secret)


def load_settings(env: dict[str, str] | None = None, dotenv: Path | None = None) -> Settings:
    """Build settings from env (defaults to os.environ plus an optional .env file)."""
    if env is None:
        env = {**_load_dotenv(dotenv or Path(os.environ.get("ENV_FILE", ".env"))), **os.environ}
    get = lambda key, default="": (env.get(key) or default).strip()  # noqa: E731

    environment = get("ENVIRONMENT", "development").lower()
    production = environment == "production"
    problems: list[str] = []

    def secret(name: str, minimum: int, required: bool) -> str:
        value = get(name)
        if not value:
            if required:
                problems.append(f"{name} is required")
            return ""
        if len(value) < minimum:
            problems.append(f"{name} must be at least {minimum} characters")
        elif _looks_placeholder(value):
            problems.append(f"{name} looks like a placeholder; generate a random value")
        return value

    secret_key = secret("SECRET_KEY", 32, True)
    bot_internal_secret = secret("BOT_INTERNAL_SECRET", 32, True)
    content_api_secret = secret("CONTENT_API_SECRET", 32, production)
    admin_password = secret("NTE_ADMIN_PASSWORD", 24, production)
    if secret_key and secret_key in (bot_internal_secret, content_api_secret, admin_password):
        problems.append("SECRET_KEY must not reuse another secret")

    bot_token = get("BOT_TOKEN")
    if bot_token and not re.fullmatch(r"\d{5,20}:[A-Za-z0-9_-]{30,64}", bot_token):
        problems.append("BOT_TOKEN format is invalid")
    if production and not bot_token:
        problems.append("BOT_TOKEN is required in production")

    database_url = get("DATABASE_URL", "sqlite:///./data/nteuzb.sqlite3")
    if not database_url.startswith(("sqlite:///", "postgresql://", "postgres://")):
        problems.append("DATABASE_URL must start with sqlite:/// or postgresql://")
    if production and database_url.startswith("sqlite") and get("ALLOW_SQLITE_IN_PRODUCTION") != "1":
        problems.append("Use PostgreSQL in production (or set ALLOW_SQLITE_IN_PRODUCTION=1 for a single small VPS)")

    site_url = get("SITE_URL", "https://nteuzb.kassiyaderoman.workers.dev").rstrip("/")
    mini_app_url = get("MINI_APP_URL").rstrip("/")
    public_base_url = get("PUBLIC_BASE_URL", "http://localhost:8000").rstrip("/")
    for name, value in (("SITE_URL", site_url), ("MINI_APP_URL", mini_app_url), ("PUBLIC_BASE_URL", public_base_url)):
        if production and value and not value.startswith("https://"):
            problems.append(f"{name} must use https:// in production")

    cors = _csv(get("CORS_ORIGINS", mini_app_url or ""))
    if "*" in cors:
        problems.append("CORS_ORIGINS must list exact origins, not *")
    if not production:
        cors += [origin for origin in ("http://localhost:5173", "http://127.0.0.1:5173") if origin not in cors]

    def integer(name: str, default: int, low: int, high: int) -> int:
        try:
            value = int(get(name, str(default)))
        except ValueError:
            problems.append(f"{name} must be an integer")
            return default
        if not low <= value <= high:
            problems.append(f"{name} must be between {low} and {high}")
        return value

    settings = Settings(
        environment=environment,
        database_url=database_url,
        secret_key=secret_key,
        bot_internal_secret=bot_internal_secret,
        bot_token=bot_token,
        bot_username=get("BOT_USERNAME", "NTEUZB_assistant_bot").lstrip("@"),
        mini_app_url=mini_app_url,
        site_url=site_url,
        content_api_secret=content_api_secret,
        admin_password=admin_password,
        cors_origins=cors,
        trust_proxy_headers=get("TRUST_PROXY_HEADERS") == "1",
        access_token_minutes=integer("ACCESS_TOKEN_MINUTES", 60, 5, 24 * 60),
        init_data_max_age=integer("INIT_DATA_MAX_AGE_SECONDS", 86400, 60, 7 * 86400),
        admin_session_hours=integer("ADMIN_SESSION_HOURS", 8, 1, 72),
        enable_workers=get("ENABLE_WORKERS", "1") == "1",
        content_poll_seconds=integer("CONTENT_POLL_SECONDS", 300, 30, 86400),
        notify_rate_per_second=float(integer("NOTIFY_RATE_PER_SECOND", 20, 1, 28)),
        log_level=get("LOG_LEVEL", "INFO").upper(),
        public_base_url=public_base_url,
    )
    if problems:
        raise ConfigError("Configuration is not safe to start:\n- " + "\n- ".join(problems))
    return settings
