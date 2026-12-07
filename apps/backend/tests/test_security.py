"""Unit tests: initData validation, access tokens, passwords, rate limiter, config safety."""

from __future__ import annotations

import json
import secrets
import time

import jwt
import pytest

from apps.backend.app.config import ConfigError, load_settings
from apps.backend.app.security.passwords import hash_password, matches_shared_password, verify_password
from apps.backend.app.security.ratelimit import RateLimiter
from apps.backend.app.security.telegram_auth import InitDataError, sign_init_data, validate_init_data
from apps.backend.app.security.tokens import TokenError, issue_access_token, verify_access_token
from .conftest import BOT_TOKEN, init_data


def test_valid_init_data_returns_identity() -> None:
    identity = validate_init_data(init_data(42, first_name="Ali", username="ali"), BOT_TOKEN)
    assert identity.telegram_id == 42 and identity.first_name == "Ali" and identity.username == "ali"


@pytest.mark.parametrize("mutate", [
    lambda raw: raw.replace("hash=", "hash=0"),                       # corrupted hash
    lambda raw: raw.replace("%22id%22%3A42", "%22id%22%3A43"),        # changed user id
    lambda raw: raw + "&extra=1",                                     # added field
    lambda raw: "&".join(p for p in raw.split("&") if not p.startswith("hash=")),  # no hash
])
def test_tampered_init_data_is_rejected(mutate) -> None:  # noqa: ANN001
    with pytest.raises(InitDataError):
        validate_init_data(mutate(init_data(42)), BOT_TOKEN)


def test_init_data_signed_with_another_bot_is_rejected() -> None:
    other = "987654321:BBH" + "x9Lk2Qw8Er5Ty1Ui7Op3As6Df0Gh4Jk2Lz"
    with pytest.raises(InitDataError):
        validate_init_data(init_data(42, token=other), BOT_TOKEN)


def test_expired_future_and_missing_auth_date() -> None:
    with pytest.raises(InitDataError, match="expired"):
        validate_init_data(init_data(42, auth_date=int(time.time()) - 90000), BOT_TOKEN)
    with pytest.raises(InitDataError, match="future"):
        validate_init_data(init_data(42, auth_date=int(time.time()) + 3600), BOT_TOKEN)
    no_date = sign_init_data({"user": json.dumps({"id": 42})}, BOT_TOKEN)
    with pytest.raises(InitDataError, match="auth_date"):
        validate_init_data(no_date, BOT_TOKEN)


def test_bot_accounts_and_duplicates_are_rejected() -> None:
    with pytest.raises(InitDataError):
        validate_init_data(init_data(42, is_bot=True), BOT_TOKEN)
    raw = init_data(42)
    with pytest.raises(InitDataError):
        validate_init_data(raw + "&auth_date=1", BOT_TOKEN)


def test_access_token_roundtrip_and_rejections() -> None:
    secret = secrets.token_hex(32)
    token, expires = issue_access_token(secret, 7, 4242, 60)
    claims = verify_access_token(secret, token)
    assert (claims.user_id, claims.telegram_id) == (7, 4242) and expires > time.time()
    with pytest.raises(TokenError):
        verify_access_token(secrets.token_hex(32), token)
    payload = jwt.decode(token, secret, algorithms=["HS256"], audience="nteuzb-miniapp")
    for change in ({"aud": "other"}, {"iss": "evil"}, {"exp": int(time.time()) - 60}, {"typ": "refresh"}):
        with pytest.raises(TokenError):
            verify_access_token(secret, jwt.encode({**payload, **change}, secret, algorithm="HS256"))
    unsigned = jwt.encode(payload, None, algorithm="none")  # alg=none must never be accepted
    with pytest.raises(TokenError):
        verify_access_token(secret, unsigned)


def test_passwords() -> None:
    stored = hash_password("correct horse battery", iterations=1000)
    assert verify_password("correct horse battery", stored)
    assert not verify_password("wrong", stored)
    assert not verify_password("x", "garbage")
    assert matches_shared_password("a" * 30, "a" * 30)
    assert not matches_shared_password("a" * 29, "a" * 30)
    assert not matches_shared_password("", "")


def test_rate_limiter_window() -> None:
    limiter = RateLimiter()
    assert all(limiter.hit("k", 3, 10, now=0) is None for _ in range(3))
    assert limiter.hit("k", 3, 10, now=1) == pytest.approx(9)
    assert limiter.hit("k", 3, 10, now=10.5) is None


def good_env(**extra: str) -> dict[str, str]:
    return {"SECRET_KEY": secrets.token_hex(32), "BOT_INTERNAL_SECRET": secrets.token_hex(24), **extra}


def test_config_requires_secrets_even_in_development() -> None:
    with pytest.raises(ConfigError, match="BOT_INTERNAL_SECRET is required"):
        load_settings({"SECRET_KEY": secrets.token_hex(32)})
    with pytest.raises(ConfigError, match="placeholder"):
        load_settings(good_env(SECRET_KEY="change-this-to-a-long-random-string-please"))
    with pytest.raises(ConfigError, match="at least 32"):
        load_settings(good_env(BOT_INTERNAL_SECRET="short"))
    shared = secrets.token_hex(24)
    with pytest.raises(ConfigError, match="reuse"):
        load_settings({"SECRET_KEY": shared, "BOT_INTERNAL_SECRET": shared})
    assert load_settings(good_env()).environment == "development"


def test_config_production_rules() -> None:
    with pytest.raises(ConfigError) as error:
        load_settings(good_env(ENVIRONMENT="production", CORS_ORIGINS="*", SITE_URL="http://x.example"))
    message = str(error.value)
    for expected in ("CONTENT_API_SECRET is required", "NTE_ADMIN_PASSWORD is required", "BOT_TOKEN is required",
                     "Use PostgreSQL", "CORS_ORIGINS", "SITE_URL must use https"):
        assert expected in message
    with pytest.raises(ConfigError, match="BOT_TOKEN format"):
        load_settings(good_env(BOT_TOKEN="123:abc"))


def test_dotenv_loader_handles_comments_and_quotes(tmp_path) -> None:  # noqa: ANN001
    from apps.backend.app.config import _load_dotenv

    path = tmp_path / ".env"
    path.write_text("# comment\nA=value   # trailing comment\nB=\"quoted # not a comment\"\nC=abc#def\n\nD=\n", encoding="utf-8")
    assert _load_dotenv(path) == {"A": "value", "B": "quoted # not a comment", "C": "abc#def", "D": ""}
