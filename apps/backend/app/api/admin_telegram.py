"""Admin panel sign-in from Telegram.

Flow:
1. In the bot an admin sends ``/admin <password>`` (SuperAdmin, the site's NTE_ADMIN_PASSWORD) or
   ``/admin <login> <password>`` (a named admin account). The bot deletes that message at once and calls
   ``POST /internal/v1/admin/telegram-login``; on success the Telegram account is linked to that admin.
2. Later a bare ``/admin`` is enough while the link is valid. A link stops working when the password changes
   or the admin account is deactivated (the same credential fingerprint check as admin sessions).
3. The bot receives a single-use URL that expires after two minutes. Opening it shows a page with one button
   (so link previews or prefetchers cannot use the token); pressing it creates a normal admin session cookie
   and redirects to /admin-panel/.
"""

from __future__ import annotations

import hmac
import html
from datetime import timedelta
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from starlette.requests import Request
from starlette.responses import HTMLResponse, RedirectResponse, Response
from starlette.routing import Route

from ..db import Conn, utcnow
from ..repositories import misc
from ..security.passwords import DUMMY_HASH, matches_shared_password, verify_password
from ..security.telegram_auth import InitDataError, validate_init_data
from ..web import ApiError, client_ip, json_response, new_token, parse_body, rate_limit, require_bot, state, token_hash
from .admin import PERMISSIONS, ROLE_LABELS, ROLE_LEVEL, _cookie, _fingerprint, _iso, _now, open_session

TOKEN_MINUTES = 2
LOGIN_PATH = "/api/v1/admin/telegram-login"


class TelegramWebAppLogin(BaseModel):
    model_config = ConfigDict(extra="forbid")
    init_data: str = Field(min_length=20, max_length=4096)


class TelegramAdminRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    telegram_id: int = Field(gt=0)
    action: Literal["login", "unlink"] = "login"
    username: str | None = Field(default=None, max_length=64)
    password: str | None = Field(default=None, max_length=256)


def _link_is_valid(request: Request, link: dict[str, Any], account: dict[str, Any] | None) -> tuple[bool, str]:
    """Returns (valid, role) for a stored link, re-checking the credential it was made with."""
    settings = state(request).settings
    if link["admin_user_id"] is None:
        valid = bool(settings.admin_password) and hmac.compare_digest(
            link["credential_fp"], _fingerprint(settings.secret_key, settings.admin_password))
        return valid, "superadmin"
    if account is None or not account["is_active"]:
        return False, "unknown"
    return hmac.compare_digest(link["credential_fp"], _fingerprint(settings.secret_key, account["password_hash"])), account["role"]


async def telegram_login_request(request: Request) -> Response:
    """Bot only: verify the password (or an existing link) and issue a single-use admin login link."""
    require_bot(request)
    app = state(request)
    body = await parse_body(request, TelegramAdminRequest)
    telegram_id, ip = body.telegram_id, client_ip(request)

    if body.action == "unlink":
        removed = await app.db.run(lambda c: c.execute("DELETE FROM admin_telegram_links WHERE telegram_id = ?",
                                                       (telegram_id,)).rowcount)
        return json_response({"unlinked": bool(removed)})

    if body.password:  # (re)link with a password: strictly rate limited per Telegram account
        rate_limit(request, "admin-telegram", 5, 15 * 60, key=str(telegram_id))
        if body.username:
            username = body.username.lower()
            account = await app.db.run(lambda c: c.one("SELECT * FROM admin_users WHERE username = ?", (username,)))
            ok = verify_password(body.password, account["password_hash"] if account else DUMMY_HASH)
            ok = ok and account is not None and bool(account["is_active"])
            actor, role = (account["username"], account["role"]) if ok and account else (username, "unknown")
            admin_user_id = account["id"] if ok and account else None
            fingerprint = _fingerprint(app.settings.secret_key, account["password_hash"]) if ok and account else ""
        else:
            ok = app.settings.admin_login_enabled and matches_shared_password(body.password, app.settings.admin_password)
            actor, role, admin_user_id = "superadmin", "superadmin", None
            fingerprint = _fingerprint(app.settings.secret_key, app.settings.admin_password) if ok else ""
        if not ok:
            await app.db.run(lambda c: misc.audit(c, actor, "unknown", "admin.telegram_login_failed", "telegram",
                                                  str(telegram_id), ip=ip))
            raise ApiError(401, "invalid_credentials", "Login yoki parol noto‘g‘ri.")

        def link(conn: Conn) -> None:
            conn.execute("DELETE FROM admin_telegram_links WHERE telegram_id = ?", (telegram_id,))
            conn.execute("INSERT INTO admin_telegram_links (telegram_id, admin_user_id, actor, credential_fp, created_at) "
                         "VALUES (?, ?, ?, ?, ?)", (telegram_id, admin_user_id, actor, fingerprint, utcnow()))
            misc.audit(conn, actor, role, "admin.telegram_link", "telegram", str(telegram_id), ip=ip)

        await app.db.run(link)
    else:
        rate_limit(request, "admin-telegram-link", 20, 15 * 60, key=str(telegram_id))

    def issue(conn: Conn) -> dict[str, Any] | None:
        link_row = conn.one("SELECT * FROM admin_telegram_links WHERE telegram_id = ?", (telegram_id,))
        if link_row is None:
            return None
        account = conn.one("SELECT * FROM admin_users WHERE id = ?", (link_row["admin_user_id"],)) \
            if link_row["admin_user_id"] is not None else None
        return {"link": link_row, "account": account}

    found = await app.db.run(issue)
    if found is None:
        raise ApiError(404, "not_linked", "Telegram hisobingiz admin sifatida ulanmagan.")
    valid, role = _link_is_valid(request, found["link"], found["account"])
    if not valid:
        await app.db.run(lambda c: c.execute("DELETE FROM admin_telegram_links WHERE telegram_id = ?", (telegram_id,)))
        raise ApiError(404, "not_linked", "Parol o‘zgargan yoki hisob o‘chirilgan. Qayta ulaning.")

    token = new_token(32)
    expires = _iso(_now() + timedelta(minutes=TOKEN_MINUTES))

    def store(conn: Conn) -> None:
        conn.execute("DELETE FROM admin_login_tokens WHERE expires_at <= ? OR telegram_id = ?", (utcnow(), telegram_id))
        conn.execute("INSERT INTO admin_login_tokens (token_hash, telegram_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
                     (token_hash(token), telegram_id, utcnow(), expires))

    await app.db.run(store)
    return json_response({"url": f"{app.settings.public_base_url}{LOGIN_PATH}?t={token}", "expires_at": expires,
                          "expires_in": TOKEN_MINUTES * 60, "actor": found["link"]["actor"], "role": role,
                          "role_label": ROLE_LABELS.get(role, role)})


PAGE = """<!doctype html><html lang="uz"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="referrer" content="no-referrer">
<meta name="robots" content="noindex"><title>NTEUZB · Admin</title>
<style>body{{margin:0;min-height:100vh;display:grid;place-items:center;background:#0b0f17;color:#e8edf5;
font:16px system-ui,sans-serif}}main{{max-width:360px;padding:28px;border:1px solid #243047;border-radius:18px;
background:#121a28;text-align:center}}button{{width:100%;margin-top:16px;padding:14px;border:0;border-radius:12px;
background:#b6f36b;color:#0b0f17;font-weight:700;font-size:1rem}}p{{color:#9fb0c8}}</style></head>
<body><main><h1>nte<b style="color:#b6f36b">uzb</b> admin</h1>{body}</main></body></html>"""


def _page(body: str, status: int = 200) -> HTMLResponse:
    return HTMLResponse(PAGE.format(body=body), status, headers={
        "cache-control": "no-store", "x-frame-options": "DENY", "referrer-policy": "no-referrer",
        "content-security-policy": "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'"})


EXPIRED = "<p>Havola eskirgan yoki allaqachon ishlatilgan. Botga qaytib, /admin buyrug‘ini qayta yuboring.</p>"


async def telegram_login_page(request: Request) -> Response:
    """GET shows a confirm button (link previews must not spend the token); POST signs in."""
    if request.method == "GET":
        token = request.query_params.get("t", "")
        if not 30 <= len(token) <= 64:
            return _page(EXPIRED, 400)
        return _page(f"""<p>Telegram orqali admin panelga kirish.</p>
<form method="post" action="{LOGIN_PATH}"><input type="hidden" name="t" value="{html.escape(token)}">
<button type="submit">Admin panelga kirish</button></form>""")

    rate_limit(request, "admin-telegram-open", 20, 15 * 60)
    form = await request.form()
    token = str(form.get("t") or "")
    app = state(request)
    hashed = token_hash(token) if 30 <= len(token) <= 64 else ""

    def consume(conn: Conn) -> dict[str, Any] | None:
        row = conn.one("SELECT * FROM admin_login_tokens WHERE token_hash = ?", (hashed,))
        if row is None or not conn.execute("DELETE FROM admin_login_tokens WHERE token_hash = ?", (hashed,)).rowcount:
            return None
        if row["expires_at"] <= utcnow():
            return None
        link_row = conn.one("SELECT * FROM admin_telegram_links WHERE telegram_id = ?", (row["telegram_id"],))
        if link_row is None:
            return None
        account = conn.one("SELECT * FROM admin_users WHERE id = ?", (link_row["admin_user_id"],)) \
            if link_row["admin_user_id"] is not None else None
        return {"link": link_row, "account": account}

    found = await app.db.run(consume) if hashed else None
    if found is None:
        return _page(EXPIRED, 400)
    valid, role = _link_is_valid(request, found["link"], found["account"])
    if not valid:
        return _page(EXPIRED, 400)
    link_row = found["link"]
    session_token, _, _ = await open_session(request, link_row["actor"], role, link_row["admin_user_id"],
                                             link_row["credential_fp"], action="admin.login_telegram")
    response = RedirectResponse("/admin-panel/", status_code=303)
    _cookie(response, session_token, app.settings.admin_session_hours * 3600)
    response.headers["cache-control"] = "no-store"
    return response


async def telegram_webapp_login(request: Request) -> Response:
    """The admin panel opened inside Telegram (web_app button): Telegram's signed initData proves who the user is;
    a linked admin gets a normal session without typing the password again."""
    rate_limit(request, "admin-telegram-webapp", 20, 15 * 60)
    app = state(request)
    body = await parse_body(request, TelegramWebAppLogin)
    if not app.settings.bot_token:
        raise ApiError(503, "telegram_disabled", "BOT_TOKEN sozlanmagan.")
    try:
        identity = validate_init_data(body.init_data, app.settings.bot_token, max_age_seconds=3600)
    except InitDataError:
        raise ApiError(401, "invalid_init_data", "Telegram ma’lumotlari tasdiqlanmadi. Botdan qayta oching.") from None

    def load(conn: Conn) -> dict[str, Any] | None:
        link_row = conn.one("SELECT * FROM admin_telegram_links WHERE telegram_id = ?", (identity.telegram_id,))
        if link_row is None:
            return None
        account = conn.one("SELECT * FROM admin_users WHERE id = ?", (link_row["admin_user_id"],)) \
            if link_row["admin_user_id"] is not None else None
        return {"link": link_row, "account": account}

    found = await app.db.run(load)
    valid, role = _link_is_valid(request, found["link"], found["account"]) if found else (False, "unknown")
    if not found or not valid:
        raise ApiError(403, "not_linked", "Bu Telegram hisobi admin sifatida ulanmagan. Botga /admin parol yuboring.")
    link_row = found["link"]
    token, csrf, expires = await open_session(request, link_row["actor"], role, link_row["admin_user_id"],
                                              link_row["credential_fp"], action="admin.login_telegram")
    response = json_response({"actor": link_row["actor"], "role": role, "role_label": ROLE_LABELS[role], "csrf_token": csrf,
                              "expires_at": expires, "permissions": sorted(p for p, level in PERMISSIONS.items()
                                                                           if ROLE_LEVEL[role] >= level)})
    _cookie(response, token, app.settings.admin_session_hours * 3600)
    return response


routes = [
    Route("/internal/v1/admin/telegram-login", telegram_login_request, methods=["POST"]),
    Route("/api/v1/admin/telegram-webapp", telegram_webapp_login, methods=["POST"]),
    Route(LOGIN_PATH, telegram_login_page, methods=["GET", "POST"]),
]
