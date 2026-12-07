"""OpenAPI 3.1 document generated from the registered routes and Pydantic models."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel
from starlette.routing import Route

from .api import admin, admin_telegram, bot_internal, users

REQUEST_MODELS: dict[tuple[str, str], type[BaseModel]] = {
    ("POST", "/api/v1/auth/telegram"): users.TelegramLogin,
    ("PATCH", "/api/v1/users/me"): users.ProfilePatch,
    ("PATCH", "/api/v1/users/me/preferences"): users.PreferencesPatch,
    ("POST", "/api/v1/users/me/favorites"): users.FavoriteCreate,
    ("POST", "/api/v1/users/me/events"): users.EventCreate,
    ("POST", "/api/v1/feedback"): users.FeedbackCreate,
    ("POST", "/internal/v1/users/upsert"): users.BotUser,
    ("POST", "/internal/v1/admin/telegram-login"): admin_telegram.TelegramAdminRequest,
    ("POST", "/api/v1/admin/telegram-webapp"): admin_telegram.TelegramWebAppLogin,
    ("POST", "/internal/v1/groups"): bot_internal.GroupReport,
    ("POST", "/internal/v1/admin/bot-action"): bot_internal.BotAdminAction,
    ("POST", "/api/v1/admin/login"): admin.Login,
    ("POST", "/api/v1/admin/content/{kind}"): admin.ContentFields,
    ("PUT", "/api/v1/admin/content/{kind}/{id}"): admin.ContentFields,
    ("POST", "/api/v1/admin/broadcasts"): admin.BroadcastCreate,
    ("POST", "/api/v1/admin/broadcasts/{id}/confirm"): admin.BroadcastConfirm,
    ("POST", "/api/v1/admin/notifications"): admin.Announcement,
    ("POST", "/api/v1/admin/users/{id}/block"): admin.BlockUser,
    ("PATCH", "/api/v1/admin/feedback/{id}"): admin.FeedbackUpdate,
    ("POST", "/api/v1/admin/admin-users"): admin.AdminCreate,
    ("PATCH", "/api/v1/admin/admin-users/{id}"): admin.AdminUpdate,
}


def build(routes: list[Route]) -> dict[str, Any]:
    paths: dict[str, Any] = {}
    for route in routes:
        if not isinstance(route, Route) or not route.path.startswith(("/api/", "/internal/")):
            continue
        path = route.path.replace(":int", "").replace(":str", "")
        for method in sorted((route.methods or {"GET"}) - {"HEAD"}):
            operation: dict[str, Any] = {"summary": (route.endpoint.__doc__ or route.name).strip().splitlines()[0],
                                         "responses": {"200": {"description": "OK"}, "4XX": {"$ref": "#/components/responses/Error"}}}
            if path.startswith("/api/v1/users") or path == "/api/v1/feedback":
                operation["security"] = [{"bearer": []}]
            elif path.startswith("/api/v1/admin") and not path.endswith(("/login", "/telegram-login", "/telegram-webapp")):
                operation["security"] = [{"adminCookie": [], "csrf": []}]
            elif path.startswith("/internal"):
                operation["security"] = [{"botSecret": []}]
            model = REQUEST_MODELS.get((method, path))
            if model:
                operation["requestBody"] = {"required": True, "content": {"application/json": {"schema": model.model_json_schema()}}}
            params = [part[1:-1] for part in path.split("/") if part.startswith("{")]
            if params:
                operation["parameters"] = [{"name": name, "in": "path", "required": True, "schema": {"type": "string"}}
                                           for name in params]
            paths.setdefault(path, {})[method.lower()] = operation
    return {
        "openapi": "3.1.0",
        "info": {"title": "NTEUZB Assistant API", "version": "1.0.0",
                 "description": "Shared API for the NTEUZB website, Telegram bot, Mini App and admin panel."},
        "paths": paths,
        "components": {
            "securitySchemes": {
                "bearer": {"type": "http", "scheme": "bearer", "bearerFormat": "JWT"},
                "adminCookie": {"type": "apiKey", "in": "cookie", "name": "__Host-nteuzb_admin_api"},
                "csrf": {"type": "apiKey", "in": "header", "name": "X-CSRF-Token"},
                "botSecret": {"type": "apiKey", "in": "header", "name": "X-Bot-Secret"},
            },
            "responses": {"Error": {"description": "Error", "content": {"application/json": {"schema": {
                "type": "object", "properties": {"error": {"type": "object", "properties": {
                    "code": {"type": "string"}, "message": {"type": "string"}, "details": {},
                    "request_id": {"type": "string"}}}}}}}}},
        },
    }
