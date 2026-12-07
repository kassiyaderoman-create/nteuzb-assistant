"""ASGI application factory: `uvicorn apps.backend.app.main:app` (run from the repository root)."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator

import anyio
from starlette.applications import Starlette
from starlette.exceptions import HTTPException
from starlette.middleware import Middleware
from starlette.middleware.cors import CORSMiddleware
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from shared.telegram_api import TelegramApi
from . import openapi
from .api import admin, admin_telegram, bot_internal, media, public, users
from .config import Settings, load_settings
from .content.service import ContentService
from .content.writer import ContentWriter
from .db import Database
from .services.notifications import worker_loop
from .web import EXCEPTION_HANDLERS, AppState, SecurityMiddleware, handle_http_exception, json_response

log = logging.getLogger("nteuzb")
ADMIN_UI = Path(__file__).resolve().parents[1] / "admin_ui"


def create_app(settings: Settings | None = None, *, db: Database | None = None, content: ContentService | None = None,
               writer: ContentWriter | None = None, telegram: TelegramApi | None = None,
               run_workers: bool | None = None) -> Starlette:
    settings = settings or load_settings()
    logging.basicConfig(level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    db = db or Database(settings.database_url)
    content = content or ContentService(settings.site_url)
    writer = writer or ContentWriter(settings.site_url, settings.content_api_secret)
    if telegram is None and settings.bot_token:
        telegram = TelegramApi(settings.bot_token)
    app_state = AppState(settings=settings, db=db, content=content, writer=writer, telegram=telegram)
    workers = settings.enable_workers if run_workers is None else run_workers

    @asynccontextmanager
    async def lifespan(app: Starlette) -> AsyncIterator[None]:
        applied = await anyio.to_thread.run_sync(db.migrate)
        if applied:
            log.info("Applied migrations: %s", ", ".join(applied))
        async with anyio.create_task_group() as group:
            if workers:
                group.start_soon(worker_loop, db, content, telegram, settings.content_poll_seconds,
                                 settings.notify_rate_per_second)
            yield
            group.cancel_scope.cancel()
        db.close()

    all_routes = [*public.routes, *users.routes, *admin.routes, *admin_telegram.routes, *bot_internal.routes, *media.routes]
    document = openapi.build(all_routes)

    async def openapi_json(request: Request) -> Response:
        return json_response(document)

    async def root(request: Request) -> Response:
        return json_response({"service": "NTEUZB Assistant API", "version": "1.0.0", "docs": "/api/v1/openapi.json",
                              "health": "/api/v1/health"})

    async def admin_redirect(request: Request) -> Response:
        return RedirectResponse("/admin-panel/", status_code=308)

    routes = [Route("/", root), Route("/api/v1/openapi.json", openapi_json), *all_routes,
              Route("/admin-panel", admin_redirect)]
    if ADMIN_UI.is_dir():
        routes.append(Mount("/admin-panel", app=StaticFiles(directory=ADMIN_UI, html=True), name="admin-ui"))

    middleware = [
        Middleware(SecurityMiddleware, production=settings.is_production),
        Middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_methods=["GET", "POST", "PATCH", "DELETE"],
                   allow_headers=["authorization", "content-type"], allow_credentials=False, max_age=600),
    ]
    app = Starlette(routes=routes, middleware=middleware, lifespan=lifespan,
                    exception_handlers={**EXCEPTION_HANDLERS, HTTPException: handle_http_exception},
                    max_body_size=64 * 1024)
    app.state.nteuzb = app_state
    return app


def __getattr__(name: str):  # noqa: ANN202 - lazy `app` so importing the module never needs env vars
    if name == "app":
        return create_app()
    raise AttributeError(name)
