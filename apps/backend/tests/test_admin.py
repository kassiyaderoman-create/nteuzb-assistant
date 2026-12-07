"""Admin Control Center: shared-password login, roles, CSRF, audit, CMS via the website, broadcasts."""

from __future__ import annotations

import uuid
from dataclasses import replace

import pytest

from .asgi_client import AsgiClient
from .conftest import ADMIN_PASSWORD, login

pytestmark = pytest.mark.anyio


async def admin_login(client: AsgiClient, password: str = ADMIN_PASSWORD, username: str | None = None) -> dict[str, str]:
    body = {"password": password} | ({"username": username} if username else {})
    response = await client.post("/api/v1/admin/login", json=body)
    assert response.status == 200, response.text
    assert any("HttpOnly" in c and "Secure" in c and "SameSite=strict" in c for c in response.set_cookies)
    return {"x-csrf-token": response.json()["csrf_token"]}


async def test_admin_routes_require_session(client) -> None:  # noqa: ANN001
    for path in ("/api/v1/admin/dashboard", "/api/v1/admin/users", "/api/v1/admin/analytics", "/api/v1/admin/sync-jobs",
                 "/api/v1/admin/audit-logs", "/api/v1/admin/broadcasts"):
        response = await client.get(path)
        assert response.status == 401 and response.json()["error"]["code"] == "admin_unauthorized"
    user = await login(client, 8001)
    assert (await client.get("/api/v1/admin/dashboard", headers=user)).status == 401, "Mini App tokens are not admin sessions"


async def test_shared_password_login_and_failures_are_audited(client) -> None:  # noqa: ANN001
    wrong = await client.post("/api/v1/admin/login", json={"password": "not-the-password-123456"})
    assert wrong.status == 401
    csrf = await admin_login(client)
    session = (await client.get("/api/v1/admin/session")).json()
    assert session["role"] == "superadmin" and "admins.manage" in session["permissions"]
    dashboard = (await client.get("/api/v1/admin/dashboard")).json()
    assert {"users", "notifications_7d", "api", "recent_activity"} <= set(dashboard)
    logs = (await client.get("/api/v1/admin/audit-logs")).json()["items"]
    assert {"admin.login", "admin.login_failed"} <= {row["action"] for row in logs}
    assert (await client.post("/api/v1/admin/logout", headers=csrf)).status == 200
    assert (await client.get("/api/v1/admin/dashboard")).status == 401


async def test_login_brute_force_is_limited(client) -> None:  # noqa: ANN001
    attacker = AsgiClient(client.app, client_ip="198.51.100.7")
    statuses = [(await attacker.post("/api/v1/admin/login", json={"password": f"guess-{i}-xxxxxxxxxxxx"})).status
                for i in range(6)]
    assert statuses[:5] == [401] * 5 and statuses[5] == 429


async def test_csrf_and_origin_are_enforced(client) -> None:  # noqa: ANN001
    csrf = await admin_login(client)
    payload = {"title": "Test", "body": "Salom", "audience": "all"}
    assert (await client.post("/api/v1/admin/broadcasts", json=payload)).status == 403
    assert (await client.post("/api/v1/admin/broadcasts", json=payload, headers={"x-csrf-token": "x" * 32})).status == 403
    evil = await client.post("/api/v1/admin/broadcasts", json=payload, headers={**csrf, "origin": "https://evil.example"})
    assert evil.status == 403
    assert (await client.post("/api/v1/admin/broadcasts", json=payload, headers=csrf)).status == 201


async def test_roles_restrict_actions(client) -> None:  # noqa: ANN001
    csrf = await admin_login(client)
    created = await client.post("/api/v1/admin/admin-users", headers=csrf,
                                json={"username": "mod1", "password": "moderator-pass-123", "role": "moderator"})
    assert created.status == 201
    duplicate = await client.post("/api/v1/admin/admin-users", headers=csrf,
                                  json={"username": "mod1", "password": "moderator-pass-123", "role": "admin"})
    assert duplicate.status == 409
    moderator = AsgiClient(client.app, client_ip="192.0.2.50")
    mod_csrf = await admin_login(moderator, "moderator-pass-123", "mod1")
    assert (await moderator.get("/api/v1/admin/dashboard")).status == 200
    assert (await moderator.get("/api/v1/admin/feedback")).status == 200
    for method, path in (("GET", "/api/v1/admin/content/promos"), ("GET", "/api/v1/admin/audit-logs"),
                         ("GET", "/api/v1/admin/users.csv"), ("POST", "/api/v1/admin/sync-jobs/cache/run"),
                         ("GET", "/api/v1/admin/admin-users")):
        response = await moderator.request(method, path, headers=mod_csrf)
        assert response.status == 403, path
    # deactivating the account ends its session immediately
    account_id = created.json()["id"]
    assert (await client.patch(f"/api/v1/admin/admin-users/{account_id}", headers=csrf, json={"is_active": False})).status == 200
    assert (await moderator.get("/api/v1/admin/dashboard")).status == 401
    bad_login = await moderator.post("/api/v1/admin/login", json={"username": "mod1", "password": "moderator-pass-123"})
    assert bad_login.status == 401


async def test_changing_the_shared_password_ends_sessions(client) -> None:  # noqa: ANN001
    await admin_login(client)
    app_state = client.app.state.nteuzb
    original = app_state.settings
    app_state.settings = replace(original, admin_password="Kd" + uuid.uuid4().hex)
    try:
        assert (await client.get("/api/v1/admin/dashboard")).status == 401
    finally:
        app_state.settings = original


async def test_content_cms_writes_to_the_website(client) -> None:  # noqa: ANN001
    csrf = await admin_login(client)
    code = "CMS" + uuid.uuid4().hex[:8].upper()
    invalid = await client.post("/api/v1/admin/content/promos", headers=csrf, json={"fields": {"title": "bad code!", "url": "https://t.me/x"}})
    assert invalid.status == 422, "the website's own validation is applied"
    created = await client.post("/api/v1/admin/content/promos", headers=csrf,
                                json={"fields": {"title": code, "url": "https://t.me/nteuzb/9", "expiry": "2099-01-01"}})
    assert created.status == 201
    record_id = created.json()["id"]
    client.app.state.nteuzb.content._cache.clear()
    codes = {item["code"] for item in (await client.get("/api/v1/promocodes")).json()["items"]}
    assert code in codes, "bot and Mini App see the new code immediately"
    assert (await client.request("DELETE", f"/api/v1/admin/content/promos/{record_id}", headers=csrf)).status == 428
    assert (await client.request("DELETE", f"/api/v1/admin/content/promos/{record_id}?confirm=1", headers=csrf)).status == 200
    assert (await client.get("/api/v1/admin/content/secrets")).status == 404
    unknown_field = await client.post("/api/v1/admin/content/news", headers=csrf, json={"fields": {"markup": "<script>"}})
    assert unknown_field.status == 422


async def test_user_management_block_and_csv(client) -> None:  # noqa: ANN001
    user = await login(client, 8101, first_name="=HYPERLINK(\"http://x\")")
    csrf = await admin_login(client)
    listing = (await client.get("/api/v1/admin/users", params={"q": "8101"})).json()
    user_id = listing["items"][0]["id"]
    assert (await client.post(f"/api/v1/admin/users/{user_id}/block", headers=csrf, json={"reason": "spam"})).status == 200
    assert (await client.get("/api/v1/users/me", headers=user)).status == 403
    csv_text = (await client.get("/api/v1/admin/users.csv", params={"q": "8101"})).text
    assert "'=HYPERLINK" in csv_text and ",=HYPERLINK" not in csv_text
    assert (await client.post(f"/api/v1/admin/users/{user_id}/unblock", headers=csrf)).status == 200
    assert (await client.get("/api/v1/users/me", headers=user)).status == 200
    detail = (await client.get(f"/api/v1/admin/users/{user_id}")).json()
    assert detail["telegram_id"] == 8101 and "preferences" in detail


async def test_broadcast_preview_confirm_is_idempotent(client) -> None:  # noqa: ANN001
    bot = {"x-bot-secret": client.app.state.nteuzb.settings.bot_internal_secret}
    for telegram_id in (8201, 8202):
        await client.post("/internal/v1/users/upsert", json={"telegram_id": telegram_id}, headers=bot)
    await client.patch("/internal/v1/users/8202/preferences", headers=bot, json={"announcements": False})
    csrf = await admin_login(client)
    insecure = await client.post("/api/v1/admin/broadcasts", headers=csrf,
                                 json={"title": "x", "body": "y", "url": "http://insecure.example"})
    assert insecure.status == 422
    draft = (await client.post("/api/v1/admin/broadcasts", headers=csrf,
                               json={"title": "1.6 <b>chiqdi</b>", "body": "Batafsil saytda", "audience": "announcements",
                                     "url": "https://nteuzb.netlify.app/"})).json()
    preview = (await client.get(f"/api/v1/admin/broadcasts/{draft['id']}/preview")).json()
    assert "&lt;b&gt;chiqdi&lt;/b&gt;" in preview["telegram_html"], "admin text is HTML-escaped for Telegram"
    assert preview["recipients"] >= 1
    assert (await client.post(f"/api/v1/admin/broadcasts/{draft['id']}/confirm", headers=csrf, json={})).status == 422
    assert (await client.post(f"/api/v1/admin/broadcasts/{draft['id']}/confirm", headers=csrf, json={"confirm": True})).status == 200
    again = await client.post(f"/api/v1/admin/broadcasts/{draft['id']}/confirm", headers=csrf, json={"confirm": True})
    assert again.status == 409, "a second click cannot send twice"
    from apps.backend.app.services.notifications import start_due_broadcasts

    db = client.app.state.nteuzb.db
    await db.run(start_due_broadcasts)
    await db.run(start_due_broadcasts)
    rows = await db.run(lambda c: c.all("SELECT u.telegram_id FROM notifications n JOIN users u ON u.id = n.user_id "
                                        "WHERE n.broadcast_id = ?", (draft["id"],)))
    telegram_ids = [row["telegram_id"] for row in rows]
    assert 8201 in telegram_ids and 8202 not in telegram_ids, "preferences respected"
    assert len(telegram_ids) == len(set(telegram_ids)), "one message per user"


async def test_feedback_moderation_and_reply(client) -> None:  # noqa: ANN001
    user = await login(client, 8301)
    bot = {"x-bot-secret": client.app.state.nteuzb.settings.bot_internal_secret}
    await client.post("/internal/v1/users/upsert", json={"telegram_id": 8301}, headers=bot)
    created = (await client.post("/api/v1/feedback", headers=user, json={"category": "content", "message": "Xato ma'lumot bor"})).json()
    csrf = await admin_login(client)
    updated = await client.patch(f"/api/v1/admin/feedback/{created['id']}", headers=csrf,
                                 json={"reply": "Rahmat, tuzatdik!", "admin_note": "fixed"})
    assert updated.status == 200 and updated.json()["status"] == "resolved" and updated.json()["reply_queued"] is True
    notes = (await client.get("/api/v1/users/me/notifications", headers=user)).json()["items"]
    assert notes[0]["kind"] == "feedback_reply"


async def test_analytics_and_sync_center(client) -> None:  # noqa: ANN001
    user = await login(client, 8401)
    await client.post("/api/v1/users/me/events", headers=user, json={"kind": "open_section", "item_type": "news"})
    await admin_login(client)
    data = (await client.get("/api/v1/admin/analytics", params={"days": "7"})).json()
    assert len(data["series"]) == 7 and data["dau"] >= 1
    assert any(row["section"] == "news" for row in data["top_sections"])
    csv_response = await client.get("/api/v1/admin/analytics", params={"days": "7", "format": "csv"})
    assert csv_response.text.startswith("date,new_users")
    sync = (await client.get("/api/v1/admin/sync-jobs")).json()
    assert {job["id"] for job in sync["jobs"]} >= {"news", "catalog", "catalog-facts", "notify"}
    assert sync["site_status"] is not None and "feeds" in sync["site_status"]
