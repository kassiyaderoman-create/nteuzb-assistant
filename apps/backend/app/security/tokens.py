"""Short-lived access tokens for Mini App users (HS256 JWT via PyJWT).

Claims: iss, aud, sub (internal user id), tg (telegram id), iat, nbf, exp, jti, typ.
All of iss/aud/exp/typ are verified; the algorithm is pinned to HS256.
"""

from __future__ import annotations

import secrets
import time
from dataclasses import dataclass

import jwt

ISSUER = "nteuzb-api"
AUDIENCE = "nteuzb-miniapp"
ALGORITHM = "HS256"


class TokenError(ValueError):
    pass


@dataclass(frozen=True)
class AccessClaims:
    user_id: int
    telegram_id: int
    expires_at: int


def issue_access_token(secret: str, user_id: int, telegram_id: int, minutes: int) -> tuple[str, int]:
    now = int(time.time())
    expires = now + minutes * 60
    payload = {"iss": ISSUER, "aud": AUDIENCE, "sub": str(user_id), "tg": telegram_id, "iat": now, "nbf": now - 5,
               "exp": expires, "jti": secrets.token_urlsafe(12), "typ": "access"}
    return jwt.encode(payload, secret, algorithm=ALGORITHM), expires


def verify_access_token(secret: str, token: str) -> AccessClaims:
    try:
        claims = jwt.decode(token, secret, algorithms=[ALGORITHM], audience=AUDIENCE, issuer=ISSUER,
                            options={"require": ["exp", "iat", "sub", "iss", "aud"]}, leeway=5)
    except jwt.PyJWTError as error:
        raise TokenError(type(error).__name__) from None
    if claims.get("typ") != "access" or not str(claims.get("sub", "")).isdigit() or not isinstance(claims.get("tg"), int):
        raise TokenError("invalid claims")
    return AccessClaims(int(claims["sub"]), claims["tg"], int(claims["exp"]))
