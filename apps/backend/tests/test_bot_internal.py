"""Bot-only endpoints: group registration and the in-chat /admin menu (stats, promo codes, broadcasts)."""

from __future__ import annotations

import uuid

import pytest

from .asgi_client import AsgiClient
from .conftest import ADMIN_PASSWORD
from .test_admin import admin_login

pytestmark = pytest.mark.anyio
ACTION = "/internal/v1/admin/bot-action"


def bot(client: AsgiClient) -> dict[str, str]:
    return {"x-bot-secret": client.app.state.nteuzb.settings.bot_internal_secret}


async def link(client: AsgiClient, telegram_id: int, **extra: str) -> None:
    body = {"telegram_id": telegram_id, "password": extra.get("password", ADMIN_PASSWORD)}
    if "username" in extra:
        body["username"] = extra["username"]
    response = await client.post("/internal/v1/admin/telegram-login", json=body, headers=bot(client))
    assert response.status == 200, response.text


async def test_groups_are_registered_updated_and_deactivated(client) -> None:  # noqa: ANN001
    assert (await client.post("/internal/v1/groups", json={"chat_id": -100123, "chat_type": "supergroup"})).status == 401
    added = await client.post("/internal/v1/groups", headers=bot(client),
                              json={"chat_id": -100123, "chat_type": "supergroup", "title": "NTE chat", "added_by": 77})
    assert added.status == 200 and added.json()["is_active"] == 1 and added.json()["title"] == "NTE chat"
    removed = await client.post("/internal/v1/groups", headers=bot(client),
                                json={"chat_id": -100123, "chat_type": "supergroup", "active": False})
    assert removed.json()["is_active"] == 0 and removed.json()["title"] == "NTE chat"
    bad = await client.post("/internal/v1/groups", headers=bot(client), json={"chat_id": 5, "chat_type": "group"})
    assert bad.status == 422


async def test_menu_requires_a_linked_admin_and_shows_stats(client) -> None:  # noqa: ANN001
    response = await client.post(ACTION, json={"telegram_id": 6001, "action": "menu"}, headers=bot(client))
    assert response.status == 404 and response.json()["error"]["code"] == "not_linked"
    await link(client, 6001)
    menu = (await client.post(ACTION, json={"telegram_id": 6001, "action": "menu"}, headers=bot(client))).json()
    assert menu["role"] == "superadmin" and menu["can"] == {"content": True, "broadcast": True}
    assert {"users", "active_7d", "groups", "promos_active"} <= set(menu["stats"])


async def test_promo_code_from_telegram_is_validated_saved_and_audited(client) -> None:  # noqa: ANN001
    await link(client, 6002)
    code = "TG" + uuid.uuid4().hex[:8].upper()
    bad = await client.post(ACTION, headers=bot(client), json={"telegram_id": 6002, "action": "promo_create", "code": "a b"})
    assert bad.status == 422
    no_source = await client.post(ACTION, headers=bot(client),
                                  json={"telegram_id": 6002, "action": "promo_create", "code": code, "url": "http://x"})
    assert no_source.status == 422
    bad_date = await client.post(ACTION, headers=bot(client), json={"telegram_id": 6002, "action": "promo_create",
                                                                    "code": code, "url": "https://t.me/x/1", "expiry": "31.12"})
    assert bad_date.status == 422
    created = await client.post(ACTION, headers=bot(client), json={"telegram_id": 6002, "action": "promo_create",
                                                                   "code": code, "url": "https://t.me/nteuzb/5"})
    assert created.status == 201 and created.json()["code"] == code
    codes = {item["code"] for item in (await client.get("/api/v1/promocodes")).json()["items"]}
    assert code in codes, "visible at once (cache invalidated)"
    again = await client.post(ACTION, headers=bot(client), json={"telegram_id": 6002, "action": "promo_create",
                                                                 "code": code.lower(), "url": "https://t.me/nteuzb/5"})
    assert again.status == 409
    await admin_login(client)
    logs = (await client.get("/api/v1/admin/audit-logs")).json()["items"]
    assert any(row["action"] == "content.create" and "telegram" in (row["details"] or "") for row in logs)


async def test_broadcast_preview_and_send(client) -> None:  # noqa: ANN001
    await link(client, 6003)
    empty = await client.post(ACTION, headers=bot(client), json={"telegram_id": 6003, "action": "broadcast_send", "text": " "})
    assert empty.status == 422
    preview = (await client.post(ACTION, headers=bot(client), json={"telegram_id": 6003, "action": "broadcast_preview",
                                                                    "text": "Yangi tadbir!\nBugun soat 20:00"})).json()
    assert preview["title"] == "Yangi tadbir!" and preview["body"] == "Bugun soat 20:00" and "recipients" in preview
    sent = await client.post(ACTION, headers=bot(client), json={"telegram_id": 6003, "action": "broadcast_send",
                                                                "text": "Yangi tadbir!\nBugun soat 20:00"})
    assert sent.status == 201
    row = await client.app.state.nteuzb.db.run(lambda c: c.one("SELECT * FROM broadcasts WHERE id = ?", (sent.json()["id"],)))
    assert row["status"] == "scheduled" and row["confirmed_by"] == "superadmin" and row["audience"] == "all"


async def test_moderator_cannot_add_codes_or_broadcast(client) -> None:  # noqa: ANN001
    csrf = await admin_login(client)
    await client.post("/api/v1/admin/admin-users", headers=csrf,
                      json={"username": "tgmod2", "password": "moderator-pass-123", "role": "moderator"})
    await link(client, 6004, username="tgmod2", password="moderator-pass-123")
    menu = (await client.post(ACTION, json={"telegram_id": 6004, "action": "menu"}, headers=bot(client))).json()
    assert menu["can"] == {"content": False, "broadcast": False}
    denied = await client.post(ACTION, headers=bot(client), json={"telegram_id": 6004, "action": "promo_create",
                                                                  "code": "MODCODE", "url": "https://t.me/x/1"})
    assert denied.status == 403
