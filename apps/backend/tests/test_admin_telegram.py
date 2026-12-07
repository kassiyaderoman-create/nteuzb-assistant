"""Admin sign-in from Telegram: /admin <password> links the account, then single-use two-minute login links."""

from __future__ import annotations

from urllib.parse import urlencode, urlsplit

import pytest

from .asgi_client import AsgiClient
from .conftest import ADMIN_PASSWORD
from .test_admin import admin_login

pytestmark = pytest.mark.anyio
URL = "/internal/v1/admin/telegram-login"


def bot(client: AsgiClient) -> dict[str, str]:
    return {"x-bot-secret": client.app.state.nteuzb.settings.bot_internal_secret}


def form(token: str) -> tuple[bytes, dict[str, str]]:
    return urlencode({"t": token}).encode(), {"content-type": "application/x-www-form-urlencoded"}


async def open_link(client: AsgiClient, url: str):  # noqa: ANN201
    parts = urlsplit(url)
    page = await client.get(parts.path + "?" + parts.query)
    token = parts.query.split("t=", 1)[1]
    body, headers = form(token)
    return page, await client.request("POST", parts.path, body=body, headers=headers)


async def test_bot_secret_is_required(client) -> None:  # noqa: ANN001
    response = await client.post(URL, json={"telegram_id": 5001, "password": ADMIN_PASSWORD})
    assert response.status == 401


async def test_password_links_then_bare_admin_issues_single_use_link(client) -> None:  # noqa: ANN001
    assert (await client.post(URL, json={"telegram_id": 5001}, headers=bot(client))).json()["error"]["code"] == "not_linked"
    wrong = await client.post(URL, json={"telegram_id": 5001, "password": "wrong-password-123456"}, headers=bot(client))
    assert wrong.status == 401
    first = await client.post(URL, json={"telegram_id": 5001, "password": ADMIN_PASSWORD}, headers=bot(client))
    assert first.status == 200 and first.json()["role"] == "superadmin" and first.json()["expires_in"] == 120
    again = (await client.post(URL, json={"telegram_id": 5001}, headers=bot(client))).json()
    assert again["url"] != first.json()["url"]

    browser = AsgiClient(client.app)
    page, signed_in = await open_link(browser, again["url"])
    assert page.status == 200 and "Admin panelga kirish" in page.text, "GET only shows a button (link previews are safe)"
    assert signed_in.status == 303 and signed_in.headers["location"] == "/admin-panel/"
    assert any("HttpOnly" in c and "SameSite=strict" in c for c in signed_in.set_cookies)
    session = (await browser.get("/api/v1/admin/session")).json()
    assert session["role"] == "superadmin"

    replay = AsgiClient(client.app)
    _, reused = await open_link(replay, again["url"])
    assert reused.status == 400, "a link works once"
    _, older = await open_link(replay, first.json()["url"])
    assert older.status == 400, "a newer link replaces the older one"

    await admin_login(client)
    actions = {row["action"] for row in (await client.get("/api/v1/admin/audit-logs")).json()["items"]}
    assert {"admin.telegram_link", "admin.telegram_login_failed", "admin.login_telegram"} <= actions


async def test_expired_link_and_unlink(client) -> None:  # noqa: ANN001
    issued = (await client.post(URL, json={"telegram_id": 5002, "password": ADMIN_PASSWORD}, headers=bot(client))).json()
    db = client.app.state.nteuzb.db
    await db.run(lambda c: c.execute("UPDATE admin_login_tokens SET expires_at = '2000-01-01T00:00:00.000000Z'"))
    _, expired = await open_link(AsgiClient(client.app), issued["url"])
    assert expired.status == 400
    assert (await client.post(URL, json={"telegram_id": 5002, "action": "unlink"}, headers=bot(client))).json()["unlinked"]
    assert (await client.post(URL, json={"telegram_id": 5002}, headers=bot(client))).status == 404


async def test_named_admin_and_deactivation_revokes_link(client) -> None:  # noqa: ANN001
    csrf = await admin_login(client)
    created = await client.post("/api/v1/admin/admin-users", headers=csrf,
                                json={"username": "tgmod", "password": "moderator-pass-123", "role": "moderator"})
    account_id = created.json()["id"]
    linked = await client.post(URL, json={"telegram_id": 5003, "username": "TGMOD", "password": "moderator-pass-123"},
                               headers=bot(client))
    assert linked.status == 200 and linked.json()["role"] == "moderator"
    await client.patch(f"/api/v1/admin/admin-users/{account_id}", headers=csrf, json={"is_active": False})
    assert (await client.post(URL, json={"telegram_id": 5003}, headers=bot(client))).status == 404


async def test_password_guessing_is_rate_limited(client) -> None:  # noqa: ANN001
    statuses = [(await client.post(URL, json={"telegram_id": 5004, "password": f"guess-{i}-xxxxxxxxxx"},
                                   headers=bot(client))).status for i in range(6)]
    assert statuses[:5] == [401] * 5 and statuses[5] == 429


async def test_bad_tokens_show_expired_page(client) -> None:  # noqa: ANN001
    browser = AsgiClient(client.app)
    assert (await browser.get("/api/v1/admin/telegram-login?t=short")).status == 400
    body, headers = form("x" * 43)
    assert (await browser.request("POST", "/api/v1/admin/telegram-login", body=body, headers=headers)).status == 400


async def test_admin_panel_opened_inside_telegram_signs_in_linked_admin(client) -> None:  # noqa: ANN001
    import json as jsonlib
    import time

    from apps.backend.app.security.telegram_auth import sign_init_data
    token = client.app.state.nteuzb.settings.bot_token

    def init_data(user_id: int, age: int = 0) -> str:
        return sign_init_data({"auth_date": str(int(time.time()) - age), "query_id": "AAE",
                               "user": jsonlib.dumps({"id": user_id, "first_name": "Admin"})}, token)

    browser = AsgiClient(client.app)
    unlinked = await browser.post("/api/v1/admin/telegram-webapp", json={"init_data": init_data(5101)})
    assert unlinked.status == 403 and unlinked.json()["error"]["code"] == "not_linked"
    await client.post(URL, json={"telegram_id": 5101, "password": ADMIN_PASSWORD}, headers=bot(client))
    forged = await browser.post("/api/v1/admin/telegram-webapp", json={"init_data": init_data(5101) + "x"})
    assert forged.status == 401
    stale = await browser.post("/api/v1/admin/telegram-webapp", json={"init_data": init_data(5101, age=7200)})
    assert stale.status == 401
    ok = await browser.post("/api/v1/admin/telegram-webapp", json={"init_data": init_data(5101)})
    assert ok.status == 200 and ok.json()["role"] == "superadmin" and ok.json()["csrf_token"]
    assert (await browser.get("/api/v1/admin/session")).json()["role"] == "superadmin"
    page = await browser.get("/admin-panel/")
    assert "https://telegram.org" in page.headers["content-security-policy"]
