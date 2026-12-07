# Testing

All results below were produced by actually running the commands on 2026-12-07 in the build environment
(Python 3.13, Node 22, Chromium 158 via Playwright). Nothing is reported as passing that was not executed.

| Suite | Command | Result |
|---|---|---|
| Website content API + sync jobs | `cd existing-website && npm test` | **10/10 passed** |
| Existing website regression | render 16 routes of the original and modified worker, compare | identical except the footer link (one added line per HTML page) |
| Backend (security, public API, users/IDOR, internal API, admin, notifications) | `python -m pytest apps/backend/tests` | **46 passed** |
| Bot (all menus, commands, callbacks, favourites, settings, feedback, search, webhook secret, dedup, config) | `python -m pytest apps/bot/tests` | **14 passed** |
| Mini App type-check | `npm run typecheck` (offline: `npx tsc -p tsconfig.offline.json`) | **0 errors** |
| Mini App unit/API/render tests | `npm test` | **8/8 passed** |
| Admin panel in a real browser | `python -m apps.backend.tests.e2e_admin_ui URL PASSWORD` | **passed** (login, all sections, create+delete content through the website, broadcast draft/preview, logout, mobile width, no console errors) |
| Mini App in a real browser inside a simulated Telegram client | `python -m apps.miniapp.tests.e2e_miniapp APP_URL API_URL BOT_TOKEN` | **passed** (signed initData → server auth, all 12 screens, favourites/settings persisted on the server, copy code, feedback, back button, browser-only mode, no console errors or failed API calls) |

Backend and bot tests run against the **real website worker**, built and served locally by
`existing-website/scripts/local-server.mjs`, not against mocks.

## What these tests cover (selection)
* forged, expired, future-dated, other-bot and tampered initData; JWT wrong key/aud/iss/exp/typ and `alg=none`
* user A cannot read or delete user B's favourites; old `?telegram_id=` access path is gone; client-sent IDs rejected
* bot internal API refuses missing or wrong secret in development; `is_new` correct; no duplicate users
* admin: unauthenticated 401, Mini App token is not an admin session, brute-force lock, CSRF and Origin checks,
  role limits, deactivation and password change end sessions, CSV injection neutralised, delete needs confirmation
* content written from the new admin panel appears on the website, in the API, the bot and the Mini App
* notifications: first run silent, preferences respected, blocked users skipped, dedup, 429 retry_after, 403 →
  user marked, retries then `failed`, scheduled broadcasts wait, double-confirm impossible, single sender lease

## Not verified in this environment
* **PostgreSQL** — `psycopg` could not be installed. All SQL is written to be portable and the casts PostgreSQL
  needs were added, but run the suite against PostgreSQL before go-live:
  `DATABASE_URL=postgresql://… python -m pytest apps/backend/tests` (needs a small fixture change: the test
  fixture uses SQLite in memory; point `make_settings` at your database).
* **Real Telegram** — no bot token or network access. Telegram calls were tested with a recording fake; test with a
  real test bot (`BOT_MODE=polling`) before switching the production bot to webhook mode.
* **Netlify runtime** — the worker and sync logic were tested in Node with an in-memory store; the live Blobs store,
  scheduled functions and `npm ci` with the real `cheerio`/`@netlify/blobs` packages run only on Netlify.
* **Docker image / docker-compose** — Docker is not available here; the files are standard but unexecuted.
* Dependency vulnerability audit (`pip-audit`, `npm audit`) — needs network.
