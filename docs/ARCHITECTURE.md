# Architecture

```
          Telegram users                         Browser users
     ┌────────────┴────────────┐                       │
  Telegram Bot           Mini App (static,          NTEUZB website (Netlify)
  apps/bot               Netlify)                   ├─ static pages (dist/)
     │ X-Bot-Secret          │ Bearer JWT            ├─ site function → worker
     └──────────┬────────────┘                       │   ├─ HTML routes (unchanged)
          NTEUZB API (apps/backend, Starlette)       │   └─ /api/content/v1/*  ◄── read (public JSON)
          ├─ public content  ── adapter ─────────────┘        ▲ signed write / sync trigger
          ├─ users, favourites, preferences, feedback         │ (HMAC, CONTENT_API_SECRET)
          ├─ admin API + Admin Control Center UI ─────────────┘
          ├─ notifications worker (new content → queue → Telegram)
          └─ PostgreSQL (users and their data only)            Netlify Blobs = game content
```

## Decisions

1. **One content system.** Game content (news, promo codes, characters, Arcs, guides, videos, banners) is never
   copied into the API database. The API reads it from the website (JSON views plus existing public pages for the
   Uzbek character profiles and guide cards), caches it (60 s–30 min) and keeps the last good copy if the site is
   unreachable (`X-Content-Stale: 1`). Admin edits are written into the website's Blobs store.
   The database holds only what the website doesn't: users, favourites, notification preferences, notifications,
   broadcasts, feedback, admin accounts and sessions, audit log, analytics events, sync runs.
   (`telegram_accounts` from the spec is merged into `users`, since Telegram is the only identity.)
2. **Starlette + Pydantic instead of FastAPI** (approved in the plan). FastAPI could not be installed in the build
   sandbox; Starlette is its foundation. An OpenAPI 3.1 document is generated from the routes and Pydantic models at
   `/api/v1/openapi.json`. Migrating route handlers to FastAPI later is mechanical.
3. **Portable SQL, no ORM.** Parameterised SQL through a thin layer (`app/db.py`) that runs on SQLite (local, tests)
   and PostgreSQL (production, `psycopg`). Migrations are plain SQL files applied in order (`schema_migrations`).
4. **Bot without aiogram.** aiogram could not be installed. The bot uses a small Bot API client
   (`shared/telegram_api.py`). Handlers take a raw update and are fully tested end to end. Polling for development,
   webhook with `secret_token` for production.
5. **Mini App: React 19 + TypeScript, built with esbuild.** Vite, React Router and TanStack Query were not
   installable. Routing (`src/router.ts`, hash routes) and caching (`src/query.ts`, stale-while-revalidate) are small
   in-house modules. Plain CSS with design tokens replaces Tailwind (the Tailwind 4 CLI was not available).
6. **Identity.** Mini App users: Telegram initData verified on the server → 60-min HS256 JWT (iss/aud/exp/typ
   checked) kept in memory only. Bot users: the bot vouches for the Telegram user from the update, over the
   internal API protected by `BOT_INTERNAL_SECRET`. A client-sent Telegram ID is never trusted.
7. **Admin identity.** The website's `NTE_ADMIN_PASSWORD` signs in as SuperAdmin (single shared password, as
   requested). The SuperAdmin can create Admin and Moderator accounts with their own passwords. Sessions are
   server-side; changing either password ends existing sessions.
8. **Notifications.** A single worker (DB lease) detects new news and promo codes (the first run records silently),
   queues one row per user (UNIQUE `user_id, dedup_key`) according to preferences, and sends at ≤ 20 msg/s with
   429/`retry_after`, 403 (blocked bot) and exponential backoff handling.

## Spec deviations (and why)

| Spec | Delivered | Reason |
|---|---|---|
| FastAPI | Starlette + Pydantic | package installs blocked in the build environment |
| SQLAlchemy + Alembic | portable SQL + SQL migration runner | same |
| aiogram 3 | own Bot API client | same |
| Vite, React Router, TanStack Query, Tailwind, Lucide | esbuild, in-house router/query, plain CSS, Unicode icons | same |
| Redis | not used | not needed: per-process rate limits, DB-based queue and lease |
| Media library | not implemented | the website has no image upload into Blobs yet; see REPORT.md |
