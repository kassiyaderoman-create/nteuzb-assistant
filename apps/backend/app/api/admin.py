"""Admin Control Center API (/api/v1/admin/*).

Authentication
- The shared NTEUZB password (NTE_ADMIN_PASSWORD, the same variable the website
  /admin uses) signs in as SuperAdmin. Named Admin/Moderator accounts can be
  created by a SuperAdmin and use their own PBKDF2-hashed passwords.
- Sessions: random token in an HttpOnly, Secure, SameSite=Strict cookie; only
  its SHA-256 is stored. Changing a password invalidates existing sessions.
- Every state-changing request needs the session's CSRF token in X-CSRF-Token
  and, when present, an Origin equal to PUBLIC_BASE_URL.
- Permissions are checked on the server for every route; every change is
  written to audit_logs.
"""

from __future__ import annotations

import csv
import hashlib
import hmac
import io
import json
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from ..content.writer import KINDS, SYNC_JOBS
from ..db import Conn, utcnow
from ..repositories import misc
from ..security.passwords import DUMMY_HASH, hash_password, matches_shared_password, verify_password
from ..services import notifications as notify
from ..web import ApiError, client_ip, json_response, new_token, paginate, parse_body, query_choice, query_text, rate_limit, \
    state, token_hash

COOKIE = "__Host-nteuzb_admin_api"
ROLE_LEVEL = {"moderator": 1, "admin": 2, "superadmin": 3}
ROLE_LABELS = {"moderator": "Moderator", "admin": "Admin", "superadmin": "SuperAdmin"}
PERMISSIONS = {
    "dashboard.view": 1, "analytics.view": 1, "users.view": 1, "feedback.manage": 1,
    "users.block": 2, "users.export": 2, "content.manage": 2, "broadcast.manage": 2, "sync.run": 2, "audit.view": 2,
    "admins.manage": 3,
}


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Login(Strict):
    password: str = Field(min_length=1, max_length=256)
    username: str | None = Field(default=None, max_length=64)


class ContentFields(Strict):
    fields: dict[str, str] = Field(default_factory=dict)

    @field_validator("fields")
    @classmethod
    def limit(cls, value: dict[str, str]) -> dict[str, str]:
        allowed = {"title", "url", "description", "expiry", "start", "end", "catalogKey", "role", "story", "build"}
        if set(value) - allowed or any(len(item) > 2048 for item in value.values()):
            raise ValueError("unknown or too long field")
        return value


class BroadcastCreate(Strict):
    title: str = Field(min_length=1, max_length=120)
    body: str = Field(default="", max_length=3000)
    url: str | None = Field(default=None, max_length=2048)
    image_url: str | None = Field(default=None, max_length=2048)
    audience: Literal["all", "news", "promocodes", "updates", "announcements"] = "all"

    @field_validator("url", "image_url")
    @classmethod
    def https_only(cls, value: str | None) -> str | None:
        if value:
            parts = urlsplit(value)
            if parts.scheme != "https" or not parts.netloc or parts.username or parts.password:
                raise ValueError("must be an https:// URL")
        return value or None


class BroadcastConfirm(Strict):
    confirm: Literal[True]
    scheduled_at: datetime | None = None


class Announcement(BroadcastCreate):
    audience: Literal["news", "promocodes", "updates", "announcements"] = "announcements"  # type: ignore[assignment]
    confirm: Literal[True]
    scheduled_at: datetime | None = None


class BlockUser(Strict):
    reason: str = Field(default="", max_length=300)


class FeedbackUpdate(Strict):
    status: Literal["new", "reviewed", "resolved", "flagged"] | None = None
    admin_note: str | None = Field(default=None, max_length=2000)
    reply: str | None = Field(default=None, min_length=1, max_length=2000)


class AdminCreate(Strict):
    username: str = Field(pattern=r"^[a-z0-9_.-]{3,32}$")
    password: str = Field(min_length=12, max_length=256)
    role: Literal["admin", "moderator"]


class AdminUpdate(Strict):
    role: Literal["admin", "moderator"] | None = None
    is_active: bool | None = None
    password: str | None = Field(default=None, min_length=12, max_length=256)


# --- session handling ---------------------------------------------------------------

def _fingerprint(secret_key: str, credential: str) -> str:
    return hmac.new(secret_key.encode(), credential.encode(), hashlib.sha256).hexdigest()[:32]


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


class Admin:
    def __init__(self, actor: str, role: str, csrf: str, token_hash_: str, admin_user_id: int | None) -> None:
        self.actor, self.role, self.csrf, self.token_hash, self.admin_user_id = actor, role, csrf, token_hash_, admin_user_id

    def can(self, permission: str) -> bool:
        return ROLE_LEVEL[self.role] >= PERMISSIONS[permission]


async def require_admin(request: Request, permission: str) -> Admin:
    app = state(request)
    token = request.cookies.get(COOKIE, "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{40,64}", token):
        raise ApiError(401, "admin_unauthorized", "Admin paneliga kiring.")
    hashed = token_hash(token)

    def load(conn: Conn) -> dict[str, Any] | None:
        session = conn.one("SELECT s.*, a.password_hash, a.is_active, a.role AS current_role FROM admin_sessions s "
                           "LEFT JOIN admin_users a ON a.id = s.admin_user_id WHERE s.token_hash = ?", (hashed,))
        if session and session["expires_at"] <= utcnow():
            conn.execute("DELETE FROM admin_sessions WHERE token_hash = ?", (hashed,))
            return None
        return session

    session = await app.db.run(load)
    if session is None:
        raise ApiError(401, "admin_unauthorized", "Sessiya tugagan. Qayta kiring.")
    if session["admin_user_id"] is None:
        valid = bool(app.settings.admin_password) and hmac.compare_digest(
            session["credential_fp"], _fingerprint(app.settings.secret_key, app.settings.admin_password))
        role = "superadmin"
    else:
        valid = bool(session["is_active"]) and hmac.compare_digest(
            session["credential_fp"], _fingerprint(app.settings.secret_key, session["password_hash"]))
        role = session["current_role"]
    if not valid:
        await app.db.run(lambda c: c.execute("DELETE FROM admin_sessions WHERE token_hash = ?", (hashed,)))
        raise ApiError(401, "admin_unauthorized", "Parol o‘zgargan yoki hisob o‘chirilgan. Qayta kiring.")
    admin = Admin(session["actor"], role, session["csrf_token"], hashed, session["admin_user_id"])
    if request.method not in ("GET", "HEAD"):
        _check_csrf(request, admin)
    if not admin.can(permission):
        raise ApiError(403, "forbidden", "Bu amal uchun huquqingiz yetarli emas.")
    rate_limit(request, "admin", 300, 60, key=admin.actor)
    return admin


def _check_csrf(request: Request, admin: Admin) -> None:
    provided = request.headers.get("x-csrf-token", "")
    if not provided or not hmac.compare_digest(provided, admin.csrf):
        raise ApiError(403, "csrf_failed", "Xavfsizlik tekshiruvi o‘tmadi. Sahifani yangilang.")
    origin = request.headers.get("origin")
    allowed = {state(request).settings.public_base_url, f"{request.url.scheme}://{request.url.netloc}"}
    if origin and origin not in allowed:
        raise ApiError(403, "csrf_failed", "So‘rov manbasi rad etildi.")


async def _audit(request: Request, admin: Admin, action: str, target_type: str | None = None, target_id: Any = None,
                 details: dict[str, Any] | None = None) -> None:
    await state(request).db.run(lambda c: misc.audit(c, admin.actor, admin.role, action, target_type,
                                                     None if target_id is None else str(target_id), details, client_ip(request)))


def _cookie(response: Response, token: str, max_age: int) -> None:
    # __Host- prefix: Secure, Path=/, no Domain. Browsers accept Secure cookies on http://localhost too.
    response.set_cookie(COOKIE, token, max_age=max_age, path="/", secure=True, httponly=True, samesite="strict")


async def open_session(request: Request, actor: str, role: str, admin_user_id: int | None, fingerprint: str,
                       action: str = "admin.login") -> tuple[str, str, str]:
    """Creates an admin session row; returns (cookie token, csrf token, expires_at)."""
    app, ip = state(request), client_ip(request)
    token, csrf = new_token(32), new_token(24)
    expires = _iso(_now() + timedelta(hours=app.settings.admin_session_hours))

    def create(conn: Conn) -> None:
        conn.execute("DELETE FROM admin_sessions WHERE expires_at <= ?", (utcnow(),))
        conn.execute("INSERT INTO admin_sessions (token_hash, admin_user_id, actor, role, csrf_token, credential_fp, "
                     "created_at, expires_at, ip) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                     (token_hash(token), admin_user_id, actor, role, csrf, fingerprint, utcnow(), expires, ip))
        if admin_user_id:
            conn.execute("UPDATE admin_users SET last_login_at = ? WHERE id = ?", (utcnow(), admin_user_id))
        misc.audit(conn, actor, role, action, ip=ip)

    await app.db.run(create)
    return token, csrf, expires


async def login(request: Request) -> Response:
    app = state(request)
    ip = client_ip(request)
    rate_limit(request, "admin-login", 5, 15 * 60, key=ip)
    body = await parse_body(request, Login)
    if body.username:
        rate_limit(request, "admin-login-user", 10, 60 * 60, key=body.username.lower())
        account = await app.db.run(lambda c: c.one("SELECT * FROM admin_users WHERE username = ?", (body.username.lower(),)))
        ok = verify_password(body.password, account["password_hash"] if account else DUMMY_HASH)
        ok = ok and account is not None and bool(account["is_active"])
        actor, role = (account["username"], account["role"]) if ok and account else (body.username.lower(), "unknown")
        fingerprint = _fingerprint(app.settings.secret_key, account["password_hash"]) if ok and account else ""
        admin_user_id = account["id"] if ok and account else None
    else:
        if not app.settings.admin_login_enabled:
            raise ApiError(503, "admin_disabled", "NTE_ADMIN_PASSWORD sozlanmagan.")
        ok = matches_shared_password(body.password, app.settings.admin_password)
        actor, role, admin_user_id = "superadmin", "superadmin", None
        fingerprint = _fingerprint(app.settings.secret_key, app.settings.admin_password)
    if not ok:
        await app.db.run(lambda c: misc.audit(c, actor, "unknown", "admin.login_failed", ip=ip))
        raise ApiError(401, "invalid_credentials", "Login yoki parol noto‘g‘ri.")
    token, csrf, expires = await open_session(request, actor, role, admin_user_id, fingerprint)
    app.limiter.reset(f"admin-login:{ip}")
    hours = app.settings.admin_session_hours
    response = json_response({"actor": actor, "role": role, "role_label": ROLE_LABELS[role], "csrf_token": csrf,
                              "expires_at": expires, "permissions": sorted(p for p, level in PERMISSIONS.items()
                                                                           if ROLE_LEVEL[role] >= level)})
    _cookie(response, token, hours * 3600)
    return response


async def logout(request: Request) -> Response:
    admin = await require_admin(request, "dashboard.view")
    await state(request).db.run(lambda c: c.execute("DELETE FROM admin_sessions WHERE token_hash = ?", (admin.token_hash,)))
    await _audit(request, admin, "admin.logout")
    response = json_response({"ok": True})
    response.delete_cookie(COOKIE, path="/", secure=True, httponly=True, samesite="strict")
    return response


async def session_info(request: Request) -> Response:
    admin = await require_admin(request, "dashboard.view")
    return json_response({"actor": admin.actor, "role": admin.role, "role_label": ROLE_LABELS[admin.role],
                          "csrf_token": admin.csrf,
                          "permissions": sorted(p for p, level in PERMISSIONS.items() if ROLE_LEVEL[admin.role] >= level)})


# --- dashboard & analytics -------------------------------------------------------------

def _since(days: int) -> str:
    return _iso(_now() - timedelta(days=days))


async def dashboard(request: Request) -> Response:
    await require_admin(request, "dashboard.view")
    app = state(request)

    def work(conn: Conn) -> dict[str, Any]:
        count = lambda sql, params=(): int(conn.scalar(sql, params) or 0)  # noqa: E731
        notif = {row["status"]: int(row["n"]) for row in conn.all(
            "SELECT status, COUNT(*) AS n FROM notifications WHERE created_at >= ? GROUP BY status", (_since(7),))}
        return {
            "users": {
                "total": count("SELECT COUNT(*) AS n FROM users"),
                "new_today": count("SELECT COUNT(*) AS n FROM users WHERE created_at >= ?", (_since(1),)),
                "new_7d": count("SELECT COUNT(*) AS n FROM users WHERE created_at >= ?", (_since(7),)),
                "active_24h": count("SELECT COUNT(*) AS n FROM users WHERE last_seen_at >= ?", (_since(1),)),
                "active_7d": count("SELECT COUNT(*) AS n FROM users WHERE last_seen_at >= ?", (_since(7),)),
                "active_30d": count("SELECT COUNT(*) AS n FROM users WHERE last_seen_at >= ?", (_since(30),)),
                "bot": count("SELECT COUNT(*) AS n FROM users WHERE last_bot_at IS NOT NULL"),
                "miniapp": count("SELECT COUNT(*) AS n FROM users WHERE last_miniapp_at IS NOT NULL"),
                "blocked": count("SELECT COUNT(*) AS n FROM users WHERE is_blocked = 1"),
                "bot_blocked": count("SELECT COUNT(*) AS n FROM users WHERE bot_blocked = 1"),
            },
            "notifications_7d": {k: notif.get(k, 0) for k in ("pending", "sent", "failed", "skipped")},
            "broadcasts": {row["status"]: int(row["n"]) for row in conn.all(
                "SELECT status, COUNT(*) AS n FROM broadcasts GROUP BY status")},
            "feedback_new": count("SELECT COUNT(*) AS n FROM feedback WHERE status = 'new'"),
            "recent_activity": conn.all("SELECT actor, role, action, target_type, target_id, created_at FROM audit_logs "
                                        "ORDER BY id DESC LIMIT 10"),
            "last_sync_runs": conn.all("SELECT job, trigger, ok, detail, started_at, finished_at FROM sync_runs "
                                       "ORDER BY id DESC LIMIT 5"),
        }

    data = await app.db.run(work)
    data["api"] = {"database": "ok" if await app.db.ping() else "unavailable", "content": app.content.health(),
                   "bot_token_configured": bool(app.settings.bot_token),
                   "content_writes_enabled": app.writer.enabled, "workers_enabled": app.settings.enable_workers}
    return json_response(data)


async def analytics(request: Request) -> Response:
    await require_admin(request, "analytics.view")
    days = int(query_choice(request, "days", {"7", "30", "90"}, "30") or 30)
    since = _since(days)

    def work(conn: Conn) -> dict[str, Any]:
        new_users = {row["day"]: int(row["n"]) for row in conn.all(
            "SELECT substr(created_at, 1, 10) AS day, COUNT(*) AS n FROM users WHERE created_at >= ? GROUP BY day", (since,))}
        active = {row["day"]: int(row["n"]) for row in conn.all(
            "SELECT substr(created_at, 1, 10) AS day, COUNT(DISTINCT user_id) AS n FROM events WHERE created_at >= ? "
            "GROUP BY day", (since,))}
        sent = {row["day"]: int(row["n"]) for row in conn.all(
            "SELECT substr(sent_at, 1, 10) AS day, COUNT(*) AS n FROM notifications WHERE status = 'sent' AND sent_at >= ? "
            "GROUP BY day", (since,))}
        series = []
        for offset in range(days - 1, -1, -1):
            day = (_now() - timedelta(days=offset)).strftime("%Y-%m-%d")
            series.append({"date": day, "new_users": new_users.get(day, 0), "active_users": active.get(day, 0),
                           "messages_sent": sent.get(day, 0)})
        distinct = lambda window: int(conn.scalar(  # noqa: E731
            "SELECT COUNT(DISTINCT user_id) AS n FROM events WHERE created_at >= ?", (_since(window),)) or 0)
        return {
            "days": days, "series": series,
            "dau": distinct(1), "wau": distinct(7), "mau": distinct(30),
            "top_sections": conn.all("SELECT item_type AS section, surface, COUNT(*) AS n FROM events WHERE kind = 'open_section' "
                                     "AND created_at >= ? GROUP BY item_type, surface ORDER BY n DESC LIMIT 15", (since,)),
            "top_items": conn.all("SELECT kind, item_type, item_id, COUNT(*) AS n FROM events WHERE kind IN "
                                  "('view_item', 'favorite_add', 'copy_code') AND created_at >= ? "
                                  "GROUP BY kind, item_type, item_id ORDER BY n DESC LIMIT 20", (since,)),
            "favorites_by_type": conn.all("SELECT item_type, COUNT(*) AS n FROM favorites GROUP BY item_type ORDER BY n DESC"),
        }

    data = await state(request).db.run(work)
    if request.query_params.get("format") == "csv":
        await require_admin(request, "users.export")
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(["date", "new_users", "active_users", "messages_sent"])
        for row in data["series"]:
            writer.writerow([row["date"], row["new_users"], row["active_users"], row["messages_sent"]])
        return Response(buffer.getvalue(), media_type="text/csv; charset=utf-8",
                        headers={"content-disposition": f'attachment; filename="nteuzb-analytics-{days}d.csv"'})
    return json_response(data)


# --- users -----------------------------------------------------------------------------

USER_COLUMNS = ("id, telegram_id, username, first_name, last_name, language_code, is_blocked, blocked_reason, bot_blocked, "
                "first_source, created_at, last_seen_at, last_bot_at, last_miniapp_at")


def _user_query(request: Request) -> tuple[str, list[Any]]:
    query = query_text(request, "q", 64).lstrip("@")
    status = query_choice(request, "status", {"blocked", "active", "bot_blocked"})
    where, params = [], []
    if query:
        if query.isdigit():
            where.append("(telegram_id = ? OR id = ?)")
            params += [int(query), int(query)]
        else:
            where.append("(LOWER(username) LIKE ? OR LOWER(first_name) LIKE ? OR LOWER(last_name) LIKE ?)")
            like = "%" + query.lower().replace("%", "").replace("_", "") + "%"
            params += [like, like, like]
    if status == "blocked":
        where.append("is_blocked = 1")
    elif status == "bot_blocked":
        where.append("bot_blocked = 1")
    elif status == "active":
        where.append("is_blocked = 0")
    return (" WHERE " + " AND ".join(where)) if where else "", params


async def list_users(request: Request) -> Response:
    await require_admin(request, "users.view")
    where, params = _user_query(request)
    rows = await state(request).db.run(lambda c: c.all(
        f"SELECT {USER_COLUMNS} FROM users{where} ORDER BY id DESC LIMIT 5000", params))
    return json_response(paginate(rows, request, 25))


def _csv_cell(value: Any) -> Any:
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value  # neutralise spreadsheet formula injection
    return value


async def export_users(request: Request) -> Response:
    admin = await require_admin(request, "users.export")
    where, params = _user_query(request)
    rows = await state(request).db.run(lambda c: c.all(f"SELECT {USER_COLUMNS} FROM users{where} ORDER BY id", params))
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(USER_COLUMNS.split(", "))
    for row in rows:
        writer.writerow([_csv_cell(row[column]) for column in USER_COLUMNS.split(", ")])
    await _audit(request, admin, "users.export", details={"rows": len(rows)})
    return Response("﻿" + buffer.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"content-disposition": 'attachment; filename="nteuzb-users.csv"'})


async def get_user(request: Request) -> Response:
    await require_admin(request, "users.view")
    user_id = request.path_params["id"]

    def work(conn: Conn) -> dict[str, Any] | None:
        user = conn.one(f"SELECT {USER_COLUMNS} FROM users WHERE id = ?", (user_id,))
        if user is None:
            return None
        from ..repositories.users import get_preferences

        return {**user, "preferences": get_preferences(conn, user_id),
                "favorites": conn.all("SELECT item_type, item_id, title, created_at FROM favorites WHERE user_id = ? "
                                      "ORDER BY id DESC LIMIT 50", (user_id,)),
                "recent_events": conn.all("SELECT surface, kind, item_type, item_id, created_at FROM events WHERE user_id = ? "
                                          "ORDER BY id DESC LIMIT 30", (user_id,)),
                "notifications": conn.all("SELECT kind, title, status, created_at, sent_at FROM notifications WHERE user_id = ? "
                                          "ORDER BY id DESC LIMIT 20", (user_id,)),
                "feedback": conn.all("SELECT id, category, message, status, created_at FROM feedback WHERE user_id = ? "
                                     "ORDER BY id DESC LIMIT 20", (user_id,))}

    data = await state(request).db.run(work)
    if data is None:
        raise ApiError(404, "not_found", "Foydalanuvchi topilmadi.")
    return json_response(data)


async def block_user(request: Request) -> Response:
    admin = await require_admin(request, "users.block")
    user_id = request.path_params["id"]
    block = request.url.path.endswith("/block")
    reason = (await parse_body(request, BlockUser)).reason if block else ""
    changed = await state(request).db.run(lambda c: c.execute(
        "UPDATE users SET is_blocked = ?, blocked_reason = ? WHERE id = ?",
        (1 if block else 0, reason or None, user_id)).rowcount)
    if not changed:
        raise ApiError(404, "not_found", "Foydalanuvchi topilmadi.")
    await _audit(request, admin, "users.block" if block else "users.unblock", "user", user_id, {"reason": reason} if reason else None)
    return json_response({"ok": True, "is_blocked": block})


# --- content CMS (writes go to the website's Blobs store) ----------------------------------

def _kind(request: Request) -> str:
    kind = request.path_params["kind"]
    if kind not in KINDS:
        raise ApiError(404, "not_found", "Bunday kontent turi yo‘q.")
    return kind


async def content_kinds(request: Request) -> Response:
    await require_admin(request, "content.manage")
    profiles = []
    content = state(request).content
    for kind, prefix in (("characters", "Personaj"), ("arcs", "Arc")):
        try:
            for item in await (content.characters() if kind == "characters" else content.arcs()):
                variant = f"/{item['page_url'].rsplit('/', 1)[-1][:-5]}" if kind == "characters" and \
                    item["name"] in ("Male Zero", "Female Zero") and item.get("page_url") else ""
                profiles.append({"key": f"{kind}/{item['catalog_id']}{variant}", "title": f"{prefix} · {item['name']}"})
        except Exception:  # noqa: BLE001 - selector is a convenience; the site validates the key anyway
            break
    return json_response({"kinds": [{"id": key, "label": label} for key, label in KINDS.items()],
                          "profile_options": profiles, "writes_enabled": state(request).writer.enabled})


async def content_list(request: Request) -> Response:
    await require_admin(request, "content.manage")
    return json_response({"items": await state(request).writer.list(_kind(request))})


async def content_create(request: Request) -> Response:
    admin = await require_admin(request, "content.manage")
    kind = _kind(request)
    body = await parse_body(request, ContentFields)
    result = await state(request).writer.save(kind, body.fields)
    await _audit(request, admin, "content.create", kind, result.get("id"), {"title": body.fields.get("title")})
    return json_response(result, 201)


async def content_item(request: Request) -> Response:
    admin = await require_admin(request, "content.manage")
    kind, record_id = _kind(request), request.path_params["id"]
    if not re.fullmatch(r"[a-f0-9-]{36}", record_id):
        raise ApiError(404, "not_found", "Yozuv topilmadi.")
    if request.method == "DELETE":
        if request.query_params.get("confirm") != "1":
            raise ApiError(428, "confirmation_required", "O‘chirishni tasdiqlang (confirm=1).")
        result = await state(request).writer.delete(kind, record_id)
        await _audit(request, admin, "content.delete", kind, record_id)
        return json_response(result)
    body = await parse_body(request, ContentFields)
    result = await state(request).writer.save(kind, body.fields, record_id)
    await _audit(request, admin, "content.update", kind, record_id, {"title": body.fields.get("title")})
    return json_response(result)


async def content_discovery(request: Request) -> Response:
    await require_admin(request, "content.manage")
    return json_response({"items": await state(request).writer.discovery()})


# --- sync center -------------------------------------------------------------------------------

async def sync_jobs(request: Request) -> Response:
    await require_admin(request, "dashboard.view")
    app = state(request)
    site: dict[str, Any] | None
    site_error = None
    try:
        site = await app.writer.status()
    except Exception as error:  # noqa: BLE001 - shown to the admin, never fatal
        site, site_error = None, getattr(error, "message", "Sayt holatini o‘qib bo‘lmadi.")
    runs = await app.db.run(lambda c: c.all("SELECT id, job, trigger, ok, detail, started_at, finished_at FROM sync_runs "
                                            "ORDER BY id DESC LIMIT 30"))
    jobs = [{"id": key, "label": label, "where": "website"} for key, label in SYNC_JOBS.items()]
    jobs.append({"id": "notify", "label": "Yangi kontentni aniqlash va bildirishnoma", "where": "backend"})
    jobs.append({"id": "cache", "label": "API keshini tozalash", "where": "backend"})
    return json_response({"jobs": jobs, "site_status": site, "site_error": site_error, "recent_runs": runs,
                          "content_cache": app.content.health()})


async def run_sync_job(request: Request) -> Response:
    admin = await require_admin(request, "sync.run")
    app = state(request)
    job = request.path_params["id"]
    rate_limit(request, "sync-run", 6, 60, key=admin.actor)
    started = utcnow()
    if job in SYNC_JOBS:
        result = await app.writer.run_sync(job)
        ok = bool(result.get("ok"))
    elif job == "notify":
        result = await notify.detect_new_content(app.db, app.content)
        ok = not result.get("error")
    elif job == "cache":
        app.content._cache.clear()  # noqa: SLF001 - deliberate admin action
        result, ok = {"cleared": True}, True
    else:
        raise ApiError(404, "not_found", "Bunday sinxronizatsiya vazifasi yo‘q.")
    await app.db.run(lambda c: misc.record_sync_run(c, job, f"manual:{admin.actor}", ok,
                                                    json.dumps(result, ensure_ascii=False), started))
    await _audit(request, admin, "sync.run", "job", job, {"ok": ok})
    return json_response({"job": job, "ok": ok, "result": result}, 200 if ok else 502)


# --- broadcasts & notifications -----------------------------------------------------------------

async def broadcasts(request: Request) -> Response:
    admin = await require_admin(request, "broadcast.manage")
    db = state(request).db
    if request.method == "GET":
        rows = await db.run(lambda c: c.all("SELECT * FROM broadcasts ORDER BY id DESC LIMIT 100"))
        for row in rows:
            row["stats"] = await db.run(lambda c, rid=row["id"]: notify.broadcast_stats(c, rid))
        return json_response({"items": rows})
    body = await parse_body(request, BroadcastCreate)
    row = await db.run(lambda c: c.one(
        "INSERT INTO broadcasts (title, body, url, image_url, audience, status, created_by, created_at) "
        "VALUES (?, ?, ?, ?, ?, 'draft', ?, ?) RETURNING *",
        (body.title, body.body, body.url, body.image_url, body.audience, admin.actor, utcnow())))
    await _audit(request, admin, "broadcast.create", "broadcast", row["id"], {"audience": body.audience})
    return json_response(row, 201)


async def broadcast_preview(request: Request) -> Response:
    await require_admin(request, "broadcast.manage")
    broadcast_id = request.path_params["id"]

    def work(conn: Conn) -> dict[str, Any] | None:
        row = conn.one("SELECT * FROM broadcasts WHERE id = ?", (broadcast_id,))
        if row is None:
            return None
        text, markup = notify.render_message(row["title"], row["body"], row["url"])
        return {"broadcast": row, "telegram_html": text, "button": markup, "recipients": notify.count_recipients(conn, row["audience"]),
                "stats": notify.broadcast_stats(conn, broadcast_id)}

    data = await state(request).db.run(work)
    if data is None:
        raise ApiError(404, "not_found", "Xabar topilmadi.")
    return json_response(data)


def _schedule_time(value: datetime | None) -> str:
    if value is None:
        return utcnow()
    if value.tzinfo is None:
        raise ApiError(422, "validation_error", "Vaqt mintaqasini ko‘rsating (masalan +05:00).")
    if value < _now() - timedelta(minutes=1) or value > _now() + timedelta(days=60):
        raise ApiError(422, "validation_error", "Rejalashtirilgan vaqt kelajakda va 60 kun ichida bo‘lishi kerak.")
    return _iso(value.astimezone(timezone.utc))


async def broadcast_confirm(request: Request) -> Response:
    admin = await require_admin(request, "broadcast.manage")
    broadcast_id = request.path_params["id"]
    body = await parse_body(request, BroadcastConfirm)
    when = _schedule_time(body.scheduled_at)
    changed = await state(request).db.run(lambda c: c.execute(
        "UPDATE broadcasts SET status = 'scheduled', scheduled_at = ?, confirmed_at = ?, confirmed_by = ? "
        "WHERE id = ? AND status = 'draft'", (when, utcnow(), admin.actor, broadcast_id)).rowcount)
    if not changed:  # already confirmed: a double click cannot send twice
        raise ApiError(409, "already_confirmed", "Bu xabar allaqachon tasdiqlangan yoki yuborilgan.")
    await _audit(request, admin, "broadcast.confirm", "broadcast", broadcast_id, {"scheduled_at": when})
    return json_response({"ok": True, "status": "scheduled", "scheduled_at": when})


async def broadcast_cancel(request: Request) -> Response:
    admin = await require_admin(request, "broadcast.manage")
    broadcast_id = request.path_params["id"]

    def work(conn: Conn) -> int:
        changed = conn.execute("UPDATE broadcasts SET status = 'cancelled', finished_at = ? WHERE id = ? "
                               "AND status IN ('draft', 'scheduled', 'sending')", (utcnow(), broadcast_id)).rowcount
        if changed:
            conn.execute("UPDATE notifications SET status = 'skipped', last_error = 'cancelled' WHERE broadcast_id = ? "
                         "AND status = 'pending'", (broadcast_id,))
        return changed

    if not await state(request).db.run(work):
        raise ApiError(409, "not_cancellable", "Bu xabarni bekor qilib bo‘lmaydi.")
    await _audit(request, admin, "broadcast.cancel", "broadcast", broadcast_id)
    return json_response({"ok": True, "status": "cancelled"})


async def announcement(request: Request) -> Response:
    """POST /admin/notifications: create and confirm a category announcement in one step."""
    admin = await require_admin(request, "broadcast.manage")
    body = await parse_body(request, Announcement)
    when = _schedule_time(body.scheduled_at)
    row = await state(request).db.run(lambda c: c.one(
        "INSERT INTO broadcasts (title, body, url, image_url, audience, status, scheduled_at, created_by, created_at, "
        "confirmed_at, confirmed_by) VALUES (?, ?, ?, ?, ?, 'scheduled', ?, ?, ?, ?, ?) RETURNING *",
        (body.title, body.body, body.url, body.image_url, body.audience, when, admin.actor, utcnow(), utcnow(), admin.actor)))
    await _audit(request, admin, "notification.announce", "broadcast", row["id"], {"audience": body.audience})
    return json_response(row, 201)


# --- feedback -----------------------------------------------------------------------------------

async def feedback_list(request: Request) -> Response:
    await require_admin(request, "feedback.manage")
    status = query_choice(request, "status", {"new", "reviewed", "resolved", "flagged"})
    rows = await state(request).db.run(lambda c: c.all(
        "SELECT f.*, u.telegram_id, u.username, u.first_name FROM feedback f LEFT JOIN users u ON u.id = f.user_id"
        + (" WHERE f.status = ?" if status else "") + " ORDER BY f.id DESC LIMIT 1000", (status,) if status else ()))
    return json_response(paginate(rows, request, 25))


async def feedback_update(request: Request) -> Response:
    admin = await require_admin(request, "feedback.manage")
    feedback_id = request.path_params["id"]
    body = await parse_body(request, FeedbackUpdate)

    def work(conn: Conn) -> dict[str, Any] | None:
        row = conn.one("SELECT * FROM feedback WHERE id = ?", (feedback_id,))
        if row is None:
            return None
        status = body.status or ("resolved" if body.reply else row["status"])
        conn.execute("UPDATE feedback SET status = ?, admin_note = ?, reply = ?, replied_at = ?, updated_at = ? WHERE id = ?",
                     (status, body.admin_note if body.admin_note is not None else row["admin_note"],
                      body.reply or row["reply"], utcnow() if body.reply else row["replied_at"], utcnow(), feedback_id))
        queued = False
        if body.reply and row["user_id"]:
            queued = notify.enqueue_for_user(conn, row["user_id"], "feedback_reply",
                                             f"feedback:{feedback_id}:{hashlib.sha256(body.reply.encode()).hexdigest()[:12]}",
                                             "Fikringizga javob", body.reply)
        return {**conn.one("SELECT * FROM feedback WHERE id = ?", (feedback_id,)), "reply_queued": queued}

    data = await state(request).db.run(work)
    if data is None:
        raise ApiError(404, "not_found", "Xabar topilmadi.")
    await _audit(request, admin, "feedback.update", "feedback", feedback_id,
                 {"status": data["status"], "replied": bool(body.reply)})
    return json_response(data)


# --- audit & admin accounts -------------------------------------------------------------------------

async def audit_logs(request: Request) -> Response:
    await require_admin(request, "audit.view")
    action = query_text(request, "action", 60)
    rows = await state(request).db.run(lambda c: c.all(
        "SELECT * FROM audit_logs" + (" WHERE action LIKE ?" if action else "") + " ORDER BY id DESC LIMIT 2000",
        (action.replace("%", "") + "%",) if action else ()))
    return json_response(paginate(rows, request, 50))


async def admin_users(request: Request) -> Response:
    admin = await require_admin(request, "admins.manage")
    db = state(request).db
    if request.method == "GET":
        return json_response({"items": await db.run(lambda c: c.all(
            "SELECT id, username, role, is_active, created_at, created_by, last_login_at FROM admin_users ORDER BY id"))})
    body = await parse_body(request, AdminCreate)

    def create(conn: Conn) -> dict[str, Any]:
        if conn.one("SELECT id FROM admin_users WHERE username = ?", (body.username,)):
            raise ApiError(409, "username_taken", "Bu login band.")
        return conn.one("INSERT INTO admin_users (username, password_hash, role, created_at, created_by) VALUES (?, ?, ?, ?, ?) "
                        "RETURNING id, username, role, is_active, created_at, created_by",
                        (body.username, hash_password(body.password), body.role, utcnow(), admin.actor))

    row = await db.run(create)
    await _audit(request, admin, "admins.create", "admin_user", row["id"], {"role": body.role})
    return json_response(row, 201)


async def admin_user_update(request: Request) -> Response:
    admin = await require_admin(request, "admins.manage")
    account_id = request.path_params["id"]
    body = await parse_body(request, AdminUpdate)
    password_hash = hash_password(body.password) if body.password else None

    def work(conn: Conn) -> dict[str, Any] | None:
        if not conn.one("SELECT id FROM admin_users WHERE id = ?", (account_id,)):
            return None
        conn.execute("UPDATE admin_users SET role = COALESCE(?, role), is_active = COALESCE(?, is_active), "
                     "password_hash = COALESCE(?, password_hash) WHERE id = ?",
                     (body.role, None if body.is_active is None else int(body.is_active), password_hash, account_id))
        if body.is_active is False or password_hash:
            conn.execute("DELETE FROM admin_sessions WHERE admin_user_id = ?", (account_id,))
        return conn.one("SELECT id, username, role, is_active, created_at, last_login_at FROM admin_users WHERE id = ?",
                        (account_id,))

    row = await state(request).db.run(work)
    if row is None:
        raise ApiError(404, "not_found", "Admin topilmadi.")
    await _audit(request, admin, "admins.update", "admin_user", account_id,
                 {k: v for k, v in body.model_dump(exclude_none=True).items() if k != "password"} |
                 ({"password_changed": True} if body.password else {}))
    return json_response(row)


routes = [
    Route("/api/v1/admin/login", login, methods=["POST"]),
    Route("/api/v1/admin/logout", logout, methods=["POST"]),
    Route("/api/v1/admin/session", session_info, methods=["GET"]),
    Route("/api/v1/admin/dashboard", dashboard, methods=["GET"]),
    Route("/api/v1/admin/analytics", analytics, methods=["GET"]),
    Route("/api/v1/admin/users", list_users, methods=["GET"]),
    Route("/api/v1/admin/users.csv", export_users, methods=["GET"]),
    Route("/api/v1/admin/users/{id:int}", get_user, methods=["GET"]),
    Route("/api/v1/admin/users/{id:int}/block", block_user, methods=["POST"]),
    Route("/api/v1/admin/users/{id:int}/unblock", block_user, methods=["POST"]),
    Route("/api/v1/admin/content", content_kinds, methods=["GET"]),
    Route("/api/v1/admin/content/discovery", content_discovery, methods=["GET"]),
    Route("/api/v1/admin/content/{kind:str}", content_list, methods=["GET"]),
    Route("/api/v1/admin/content/{kind:str}", content_create, methods=["POST"]),
    Route("/api/v1/admin/content/{kind:str}/{id:str}", content_item, methods=["PUT", "DELETE"]),
    Route("/api/v1/admin/sync-jobs", sync_jobs, methods=["GET"]),
    Route("/api/v1/admin/sync-jobs/{id:str}/run", run_sync_job, methods=["POST"]),
    Route("/api/v1/admin/broadcasts", broadcasts, methods=["GET", "POST"]),
    Route("/api/v1/admin/broadcasts/{id:int}/preview", broadcast_preview, methods=["GET"]),
    Route("/api/v1/admin/broadcasts/{id:int}/confirm", broadcast_confirm, methods=["POST"]),
    Route("/api/v1/admin/broadcasts/{id:int}/cancel", broadcast_cancel, methods=["POST"]),
    Route("/api/v1/admin/notifications", announcement, methods=["POST"]),
    Route("/api/v1/admin/feedback", feedback_list, methods=["GET"]),
    Route("/api/v1/admin/feedback/{id:int}", feedback_update, methods=["PATCH"]),
    Route("/api/v1/admin/audit-logs", audit_logs, methods=["GET"]),
    Route("/api/v1/admin/admin-users", admin_users, methods=["GET", "POST"]),
    Route("/api/v1/admin/admin-users/{id:int}", admin_user_update, methods=["PATCH"]),
]
