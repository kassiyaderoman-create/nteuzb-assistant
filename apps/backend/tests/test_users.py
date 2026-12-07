"""Mini App login, IDOR protection, preferences, favorites, feedback and the bot's internal API."""

from __future__ import annotations

import time

import pytest

from .conftest import init_data, login

pytestmark = pytest.mark.anyio


async def test_login_creates_one_user_and_returns_token(client) -> None:  # noqa: ANN001
    first = await client.post("/api/v1/auth/telegram", json={"init_data": init_data(5001, first_name="Aziz")})
    assert first.status == 200 and first.json()["is_new"] is True
    second = await client.post("/api/v1/auth/telegram", json={"init_data": init_data(5001, first_name="Aziz B")})
    assert second.json()["is_new"] is False and second.json()["user"]["first_name"] == "Aziz B"
    count = await client.app.state.nteuzb.db.run(lambda c: c.scalar("SELECT COUNT(*) AS n FROM users WHERE telegram_id = 5001"))
    assert count == 1
    me = await client.get("/api/v1/users/me", headers={"authorization": "Bearer " + second.json()["access_token"]})
    assert me.status == 200 and me.json()["telegram_id"] == 5001 and me.json()["preferences"]["news"] is True


async def test_login_rejects_forged_and_expired_init_data(client) -> None:  # noqa: ANN001
    forged = init_data(5002).replace("hash=", "hash=f")[:-1]
    response = await client.post("/api/v1/auth/telegram", json={"init_data": forged})
    assert response.status == 401 and response.json()["error"]["code"] == "invalid_init_data"
    old = await client.post("/api/v1/auth/telegram", json={"init_data": init_data(5002, auth_date=int(time.time()) - 200000)})
    assert old.status == 401
    extra = await client.post("/api/v1/auth/telegram", json={"init_data": init_data(5002), "telegram_id": 1})
    assert extra.status == 422, "unknown fields such as a client-sent telegram_id are refused"


async def test_user_endpoints_require_a_valid_token(client) -> None:  # noqa: ANN001
    for path in ("/api/v1/users/me", "/api/v1/users/me/favorites", "/api/v1/users/me/preferences",
                 "/api/v1/users/me/notifications"):
        assert (await client.get(path)).status == 401
        assert (await client.get(path, headers={"authorization": "Bearer abc.def.ghi"})).status == 401
    legacy = await client.get("/api/v1/users/me", params={"telegram_id": 5001})
    assert legacy.status == 401, "the old ?telegram_id= access path no longer works"


async def test_favorites_are_isolated_between_users(client) -> None:  # noqa: ANN001
    alice, bob = await login(client, 6001), await login(client, 6002)
    created = await client.post("/api/v1/users/me/favorites", headers=alice,
                                json={"item_type": "character", "item_id": "adler", "title": "Adler"})
    assert created.status == 201
    again = await client.post("/api/v1/users/me/favorites", headers=alice,
                              json={"item_type": "character", "item_id": "adler", "title": "Adler"})
    assert again.status == 200 and again.json()["id"] == created.json()["id"], "no duplicates"
    favorite_id = created.json()["id"]
    assert (await client.get("/api/v1/users/me/favorites", headers=bob)).json()["items"] == []
    stolen = await client.delete(f"/api/v1/users/me/favorites/{favorite_id}", headers=bob)
    assert stolen.status == 404, "Bob cannot delete Alice's favorite"
    assert len((await client.get("/api/v1/users/me/favorites", headers=alice)).json()["items"]) == 1
    assert (await client.delete(f"/api/v1/users/me/favorites/{favorite_id}", headers=alice)).status == 200
    bad = await client.post("/api/v1/users/me/favorites", headers=alice,
                            json={"item_type": "user", "item_id": "x", "title": "x"})
    assert bad.status == 422


async def test_preferences_persist_and_validate(client) -> None:  # noqa: ANN001
    headers = await login(client, 6101)
    updated = await client.patch("/api/v1/users/me/preferences", headers=headers, json={"news": False, "promocodes": True})
    assert updated.status == 200 and updated.json()["news"] is False
    assert (await client.get("/api/v1/users/me/preferences", headers=headers)).json()["news"] is False
    assert (await client.patch("/api/v1/users/me/preferences", headers=headers, json={})).status == 422
    assert (await client.patch("/api/v1/users/me/preferences", headers=headers, json={"news": "maybe"})).status == 422
    assert (await client.patch("/api/v1/users/me/preferences", headers=headers, body=b"{", )).status == 415


async def test_feedback_uses_token_identity_and_is_rate_limited(client) -> None:  # noqa: ANN001
    headers = await login(client, 6201)
    for index in range(5):
        response = await client.post("/api/v1/feedback", headers=headers,
                                     json={"category": "bug", "message": f"Xato topildi {index}"})
        assert response.status == 201
    assert (await client.post("/api/v1/feedback", headers=headers, json={"message": "yana bitta xabar"})).status == 429
    spoof = await client.post("/api/v1/feedback", headers=headers, json={"message": "salom dunyo", "telegram_id": 1})
    assert spoof.status == 422
    rows = await client.app.state.nteuzb.db.run(lambda c: c.all(
        "SELECT u.telegram_id FROM feedback f JOIN users u ON u.id = f.user_id"))
    assert {row["telegram_id"] for row in rows} == {6201}
    assert (await client.post("/api/v1/feedback", json={"message": "anonymous spam"})).status == 401


async def test_account_delete_removes_personal_data(client) -> None:  # noqa: ANN001
    headers = await login(client, 6301)
    await client.post("/api/v1/users/me/favorites", headers=headers, json={"item_type": "news", "item_id": "abc", "title": "t"})
    assert (await client.delete("/api/v1/users/me", headers=headers)).status == 200
    assert (await client.get("/api/v1/users/me", headers=headers)).status == 401
    left = await client.app.state.nteuzb.db.run(lambda c: c.scalar(
        "SELECT COUNT(*) AS n FROM favorites f LEFT JOIN users u ON u.id = f.user_id WHERE u.id IS NULL"))
    assert left == 0


# --- bot internal API ----------------------------------------------------------------

def bot_headers(client) -> dict[str, str]:  # noqa: ANN001
    return {"x-bot-secret": client.app.state.nteuzb.settings.bot_internal_secret}


async def test_internal_api_requires_secret_in_development(client) -> None:  # noqa: ANN001
    assert not client.app.state.nteuzb.settings.is_production
    payload = {"telegram_id": 7001, "first_name": "Bot user"}
    assert (await client.post("/internal/v1/users/upsert", json=payload)).status == 401
    assert (await client.post("/internal/v1/users/upsert", json=payload, headers={"x-bot-secret": "wrong"})).status == 401
    first = await client.post("/internal/v1/users/upsert", json=payload, headers=bot_headers(client))
    second = await client.post("/internal/v1/users/upsert", json=payload, headers=bot_headers(client))
    assert first.json()["is_new"] is True and second.json()["is_new"] is False


async def test_bot_and_miniapp_share_favorites_and_preferences(client) -> None:  # noqa: ANN001
    await client.post("/internal/v1/users/upsert", json={"telegram_id": 7101, "first_name": "Sync"}, headers=bot_headers(client))
    added = await client.post("/internal/v1/users/7101/favorites", headers=bot_headers(client),
                              json={"item_type": "guide", "item_id": "mission-the-records-collector", "title": "The Records Collector"})
    assert added.status == 201
    await client.patch("/internal/v1/users/7101/preferences", headers=bot_headers(client), json={"promocodes": False})
    miniapp = await login(client, 7101)
    favorites = (await client.get("/api/v1/users/me/favorites", headers=miniapp)).json()["items"]
    assert [item["item_id"] for item in favorites] == ["mission-the-records-collector"]
    assert (await client.get("/api/v1/users/me/preferences", headers=miniapp)).json()["promocodes"] is False
    await client.patch("/api/v1/users/me/preferences", headers=miniapp, json={"promocodes": True})
    assert (await client.get("/internal/v1/users/7101/preferences", headers=bot_headers(client))).json()["promocodes"] is True
    removed = await client.request("DELETE", "/internal/v1/users/7101/favorites", headers=bot_headers(client),
                                   json={"item_type": "guide", "item_id": "mission-the-records-collector", "title": "x"})
    assert removed.json()["deleted"] is True
    assert (await client.get("/internal/v1/users/9999/preferences", headers=bot_headers(client))).status == 404
