from __future__ import annotations

import json
import os
import secrets
import socket
import subprocess
import time
import urllib.request
from pathlib import Path
from typing import Any, Iterator

import pytest

from apps.backend.app.config import load_settings
from apps.backend.app.content.signing import sign
from apps.backend.app.db import Database
from apps.backend.app.main import create_app
from apps.backend.app.security.telegram_auth import sign_init_data
from .asgi_client import AsgiClient

ROOT = Path(__file__).resolve().parents[3]
WEBSITE = ROOT / "existing-website"
os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1,localhost"

BOT_TOKEN = "123456789:AAH" + "x9Lk2Qw8Er5Ty1Ui7Op3As6Df0Gh4Jk2Lz"
CONTENT_SECRET = secrets.token_hex(24)
ADMIN_PASSWORD = "Vq" + secrets.token_hex(14)


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture(scope="session")
def site_url() -> Iterator[str]:
    """The real website worker, built and served locally with an in-memory Blobs store."""
    subprocess.run(["node", "scripts/build.mjs"], cwd=WEBSITE, check=True, capture_output=True)
    port = _free_port()
    process = subprocess.Popen(["node", "scripts/local-server.mjs", "--port", str(port)], cwd=WEBSITE,
                               env={**os.environ, "CONTENT_API_SECRET": CONTENT_SECRET, "NTE_ADMIN_PASSWORD": ADMIN_PASSWORD},
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    url = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            urllib.request.urlopen(url + "/api/content/v1/game.json", timeout=1)
            break
        except OSError:
            time.sleep(0.1)
    else:
        process.kill()
        raise RuntimeError("website server did not start")
    yield url
    process.kill()
    process.wait()


def site_write(site_url: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Seed website content through the same signed endpoint the admin panel uses."""
    url = site_url + "/api/content/v1/admin/records"
    body = json.dumps(payload).encode()
    request = urllib.request.Request(url, data=body, method="POST",
                                     headers={**sign(CONTENT_SECRET, "POST", url, body), "content-type": "application/json"})
    with urllib.request.urlopen(request, timeout=5) as response:
        return json.loads(response.read())


def make_settings(site: str, **overrides: str):  # noqa: ANN201
    env = {"SECRET_KEY": secrets.token_hex(32), "BOT_INTERNAL_SECRET": secrets.token_hex(24), "BOT_TOKEN": BOT_TOKEN,
           "DATABASE_URL": "sqlite:///:memory:", "SITE_URL": site, "CONTENT_API_SECRET": CONTENT_SECRET,
           "NTE_ADMIN_PASSWORD": ADMIN_PASSWORD, "ENABLE_WORKERS": "0", "LOG_LEVEL": "WARNING"}
    env.update(overrides)
    return load_settings(env)


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def app(site_url: str):  # noqa: ANN201
    settings = make_settings(site_url)
    database = Database(settings.database_url)
    database.migrate()
    application = create_app(settings, db=database, run_workers=False)
    yield application
    database.close()


@pytest.fixture
def client(app) -> AsgiClient:  # noqa: ANN001
    return AsgiClient(app)


def init_data(telegram_id: int = 1001, *, auth_date: int | None = None, token: str = BOT_TOKEN, **user: Any) -> str:
    profile = {"id": telegram_id, "first_name": user.pop("first_name", "Test"), "username": user.pop("username", f"user{telegram_id}"),
               "language_code": "uz", **user}
    return sign_init_data({"auth_date": str(auth_date or int(time.time())), "query_id": "AAH" + str(telegram_id),
                           "user": json.dumps(profile, separators=(",", ":"))}, token)


async def login(client: AsgiClient, telegram_id: int = 1001, **user: Any) -> dict[str, str]:
    response = await client.post("/api/v1/auth/telegram", json={"init_data": init_data(telegram_id, **user)})
    assert response.status == 200, response.text
    return {"authorization": "Bearer " + response.json()["access_token"]}
