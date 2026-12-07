"""Password checks for the admin panel.

The shared site password (NTE_ADMIN_PASSWORD) is compared the same way the
website worker does it: SHA-256 both sides, then a constant-time compare.
Named admin accounts store PBKDF2-SHA256 hashes (600k iterations, OWASP 2023+).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets

ITERATIONS = 600_000


def matches_shared_password(candidate: str, expected: str) -> bool:
    if not expected or not candidate or len(candidate) > 256:
        return False
    return hmac.compare_digest(hashlib.sha256(candidate.encode()).digest(), hashlib.sha256(expected.encode()).digest())


def hash_password(password: str, iterations: int = ITERATIONS) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iterations)
    return "pbkdf2_sha256${}${}${}".format(iterations, base64.b64encode(salt).decode(), base64.b64encode(digest).decode())


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, iterations, salt, digest = stored.split("$")
        if scheme != "pbkdf2_sha256" or len(password) > 256:
            return False
        actual = hashlib.pbkdf2_hmac("sha256", password.encode(), base64.b64decode(salt), int(iterations))
        return hmac.compare_digest(actual, base64.b64decode(digest))
    except (ValueError, TypeError):
        return False


# Constant-cost dummy used when a username does not exist, so response time
# does not reveal which usernames are valid.
DUMMY_HASH = hash_password(secrets.token_urlsafe(16), iterations=ITERATIONS)
