"""Shared HTTP plumbing: app state, consistent JSON errors, validation,
pagination, authentication helpers and security middleware."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import secrets
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, TypeVar

from pydantic import BaseModel, ValidationError
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .config import Settings
from .content.service import ContentService, ContentUnavailable
from .content.writer import ContentWriteError, ContentWriter
from .db import Database
from .security.ratelimit import RateLimiter
from .security.tokens import TokenError, verify_access_token

log = logging.getLogger("nteuzb.api")
M = TypeVar("M", bound=BaseModel)


@dataclass
class AppState:
    settings: Settings
    db: Database
    content: ContentService
    writer: ContentWriter
    limiter: RateLimiter = field(default_factory=RateLimiter)
    telegram: Any = None  # shared.telegram_api.TelegramApi when BOT_TOKEN is set
    started_at: float = field(default_factory=time.time)


def state(request: Request) -> AppState:
    return request.app.state.nteuzb


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, details: Any = None, headers: dict[str, str] | None = None):
        super().__init__(message)
        self.status, self.code, self.message, self.details, self.headers = status, code, message, details, headers


def json_response(data: Any, status: int = 200, headers: dict[str, str] | None = None) -> JSONResponse:
    return JSONResponse(data, status_code=status, headers=headers)


def error_body(code: str, message: str, details: Any = None, request_id: str | None = None) -> dict[str, Any]:
    error: dict[str, Any] = {"code": code, "message": message}
    if details is not None:
        error["details"] = details
    if request_id:
        error["request_id"] = request_id
    return {"error": error}


async def handle_api_error(request: Request, exc: Exception) -> Response:
    assert isinstance(exc, ApiError)
    return JSONResponse(error_body(exc.code, exc.message, exc.details, request.scope.get("request_id")),
                        status_code=exc.status, headers=exc.headers)


async def handle_content_unavailable(request: Request, exc: Exception) -> Response:
    return JSONResponse(error_body("content_unavailable", "Kontent hozircha mavjud emas. Birozdan keyin qayta urinib ko‘ring.",
                                   request_id=request.scope.get("request_id")), status_code=503, headers={"retry-after": "30"})


async def handle_content_write(request: Request, exc: Exception) -> Response:
    assert isinstance(exc, ContentWriteError)
    return JSONResponse(error_body(exc.code, exc.message, request_id=request.scope.get("request_id")), status_code=exc.status)


async def handle_http_exception(request: Request, exc: Exception) -> Response:
    status = getattr(exc, "status_code", 500)
    messages = {404: ("not_found", "Topilmadi."), 405: ("method_not_allowed", "Bu usul qo‘llab-quvvatlanmaydi."),
                413: ("payload_too_large", "So‘rov hajmi juda katta.")}
    code, message = messages.get(status, ("http_error", "So‘rovni bajarib bo‘lmadi."))
    return JSONResponse(error_body(code, message, request_id=request.scope.get("request_id")), status_code=status)


async def handle_unexpected(request: Request, exc: Exception) -> Response:
    log.exception("Unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse(error_body("internal_error", "Ichki xato yuz berdi. Keyinroq qayta urinib ko‘ring.",
                                   request_id=request.scope.get("request_id")), status_code=500)


EXCEPTION_HANDLERS: dict[Any, Callable[..., Awaitable[Response]]] = {
    ApiError: handle_api_error, ContentUnavailable: handle_content_unavailable,
    ContentWriteError: handle_content_write, Exception: handle_unexpected,
}


async def parse_body(request: Request, model: type[M]) -> M:
    if not request.headers.get("content-type", "").startswith("application/json"):
        raise ApiError(415, "unsupported_media_type", "So‘rov JSON formatida bo‘lishi kerak.")
    raw = await request.body()
    try:
        data = json.loads(raw or b"null")
    except ValueError:
        raise ApiError(400, "invalid_json", "JSON noto‘g‘ri.") from None
    try:
        return model.model_validate(data)
    except ValidationError as error:
        details = [{"field": ".".join(str(part) for part in item["loc"]), "message": item["msg"]}
                   for item in error.errors(include_url=False, include_context=False, include_input=False)]
        raise ApiError(422, "validation_error", "Ma’lumotlar noto‘g‘ri to‘ldirilgan.", details) from None


def query_int(request: Request, name: str, default: int, low: int, high: int) -> int:
    raw = request.query_params.get(name)
    if raw is None or raw == "":
        return default
    if not raw.isdigit() or not low <= int(raw) <= high:
        raise ApiError(422, "validation_error", f"'{name}' {low}–{high} oralig‘ida bo‘lishi kerak.")
    return int(raw)


def query_choice(request: Request, name: str, choices: set[str] | tuple[str, ...], default: str | None = None) -> str | None:
    raw = request.query_params.get(name) or default
    if raw is not None and raw not in choices:
        raise ApiError(422, "validation_error", f"'{name}' qiymati noto‘g‘ri.", {"allowed": sorted(choices)})
    return raw


def query_text(request: Request, name: str, limit: int = 100) -> str:
    value = (request.query_params.get(name) or "").strip()
    if len(value) > limit:
        raise ApiError(422, "validation_error", f"'{name}' juda uzun.")
    return value


def paginate(items: list[Any], request: Request, default_size: int = 20, max_size: int = 100) -> dict[str, Any]:
    page = query_int(request, "page", 1, 1, 10_000)
    size = query_int(request, "per_page", default_size, 1, max_size)
    total = len(items)
    start = (page - 1) * size
    return {"items": items[start:start + size], "page": page, "per_page": size, "total": total,
            "pages": max(1, -(-total // size))}


def client_ip(request: Request) -> str:
    if state(request).settings.trust_proxy_headers:
        forwarded = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
        if forwarded:
            return forwarded[:64]
    return request.client.host if request.client else "unknown"


def rate_limit(request: Request, bucket: str, limit: int, window: float, key: str | None = None) -> None:
    wait = state(request).limiter.hit(f"{bucket}:{key or client_ip(request)}", limit, window)
    if wait is not None:
        raise ApiError(429, "rate_limited", "Juda ko‘p so‘rov yuborildi. Birozdan keyin urinib ko‘ring.",
                       headers={"retry-after": str(max(1, int(wait + 0.999)))})


@dataclass(frozen=True)
class CurrentUser:
    id: int
    telegram_id: int


async def require_user(request: Request) -> tuple[CurrentUser, dict[str, Any]]:
    """Identity comes only from a verified access token. Client-sent IDs are ignored."""
    header = request.headers.get("authorization", "")
    if not header.startswith("Bearer ") or len(header) > 2048:
        raise ApiError(401, "unauthorized", "Avval Telegram orqali kiring.", headers={"www-authenticate": "Bearer"})
    try:
        claims = verify_access_token(state(request).settings.secret_key, header[7:].strip())
    except TokenError:
        raise ApiError(401, "invalid_token", "Sessiya muddati tugagan. Mini Appni qayta oching.",
                       headers={"www-authenticate": 'Bearer error="invalid_token"'}) from None
    from .repositories import users as users_repo

    user = await state(request).db.run(lambda c: users_repo.get_user(c, claims.user_id))
    if user is None or user["telegram_id"] != claims.telegram_id:
        raise ApiError(401, "invalid_token", "Hisob topilmadi. Mini Appni qayta oching.")
    if user["is_blocked"]:
        raise ApiError(403, "account_blocked", "Hisobingiz administrator tomonidan cheklangan.")
    rate_limit(request, "user", 120, 60, key=str(user["id"]))
    return CurrentUser(user["id"], user["telegram_id"]), user


def require_bot(request: Request) -> None:
    """Server-to-server calls from the bot process. Always required, in every environment."""
    provided = request.headers.get("x-bot-secret", "")
    expected = state(request).settings.bot_internal_secret
    if not provided or not hmac.compare_digest(hashlib.sha256(provided.encode()).digest(),
                                               hashlib.sha256(expected.encode()).digest()):
        raise ApiError(401, "unauthorized", "Ichki so‘rov rad etildi.")


def new_token(bytes_: int = 32) -> str:
    return secrets.token_urlsafe(bytes_)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


# --- middleware ------------------------------------------------------------

API_CSP = "default-src 'none'; frame-ancestors 'none'"
ADMIN_CSP = ("default-src 'self'; script-src 'self' https://telegram.org; style-src 'self'; img-src 'self' https: data:; "
             "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'; object-src 'none'")


class SecurityMiddleware:
    """Request id, access log, security headers and Cache-Control defaults."""

    def __init__(self, app: ASGIApp, production: bool) -> None:
        self.app = app
        self.production = production

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request_id = uuid.uuid4().hex[:16]
        scope["request_id"] = request_id
        path: str = scope["path"]
        started = time.perf_counter()
        status_holder = {"status": 500}

        async def send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                status_holder["status"] = message["status"]
                headers = [(k, v) for k, v in message.get("headers", []) if k.lower() not in (b"server",)]
                names = {k.lower() for k, _ in headers}
                extra = {
                    b"x-request-id": request_id.encode(), b"x-content-type-options": b"nosniff",
                    b"referrer-policy": b"strict-origin-when-cross-origin", b"x-frame-options": b"DENY",
                    b"permissions-policy": b"camera=(), microphone=(), geolocation=()",
                    b"content-security-policy": (ADMIN_CSP if path.startswith("/admin-panel") else API_CSP).encode(),
                }
                if self.production:
                    extra[b"strict-transport-security"] = b"max-age=31536000; includeSubDomains"
                if b"cache-control" not in names:
                    private = path.startswith(("/api/v1/users", "/api/v1/auth", "/api/v1/admin", "/internal", "/api/v1/feedback"))
                    extra[b"cache-control"] = b"no-store" if private or scope["method"] != "GET" else b"public, max-age=30"
                headers += [(k, v) for k, v in extra.items() if k not in names]
                message = {**message, "headers": headers}
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            log.info("%s %s %s %.1fms id=%s", scope["method"], path, status_holder["status"],
                     (time.perf_counter() - started) * 1000, request_id)
