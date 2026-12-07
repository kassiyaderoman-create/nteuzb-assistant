# NTEUZB Assistant

The NTEUZB ecosystem for Uzbek-speaking Neverness to Everness players: the existing **website**, a
**Telegram bot**, a **Telegram Mini App**, a shared **REST API** and an **Admin Control Center**. All of them
show the same content, because game content has a single source of truth: the website's Netlify Blobs store.

```
existing-website/   the existing NTEUZB site (Netlify) + new content API, shared sync jobs
apps/backend/       API (Starlette + Pydantic), admin API + admin UI (admin_ui/), notifications worker
apps/bot/           Telegram bot (polling for dev, webhook for production)
apps/miniapp/       Telegram Mini App (React 19 + TypeScript, esbuild)
shared/             HTTP client and Telegram Bot API client used by the API and the bot
scripts/            dev-env.sh (generates a local .env.local with random secrets)
docs/               AUDIT, ARCHITECTURE, API, DEPLOYMENT, SECURITY, TESTING, REPORT
legacy/             the previous assistant scaffold (v0), kept for reference, not used
```

## Local development
Requirements: Python 3.12+, Node 22+.
```bash
pip install -r apps/backend/requirements-dev.txt
./scripts/dev-env.sh && set -a && . ./.env.local && set +a     # random local secrets

# 1) website (serves the real worker with an in-memory store)
(cd existing-website && node scripts/build.mjs && node scripts/local-server.mjs --port 8888) &
# 2) API + admin panel → http://127.0.0.1:8000/admin-panel/ (password: NTE_ADMIN_PASSWORD in .env.local)
python -m uvicorn apps.backend.app.main:app --port 8000 &
# 3) bot (needs a real test bot token in BOT_TOKEN)
BOT_MODE=polling python -m apps.bot.main &
# 4) Mini App → serve apps/miniapp/dist (open it through the bot in Telegram for login features)
(cd apps/miniapp && npm ci && API_URL=http://127.0.0.1:8000 npm run build && npx serve dist -l 5173)
```

## Tests
```bash
(cd existing-website && npm test)          # website content API + sync jobs
python -m pytest                           # API + bot, against the real website worker
(cd apps/miniapp && npm run typecheck && npm test)
```
Browser end-to-end checks (Playwright): see docs/TESTING.md.

## Deploy
docs/DEPLOYMENT.md — Netlify (website + Mini App), Docker/VPS or Render (API, PostgreSQL, bot), BotFather setup.
