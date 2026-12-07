# Deployment

Four pieces: the existing **website** (Netlify), the **API** (+ PostgreSQL), the **bot**, the **Mini App** (static).
Nothing here has been deployed from the build environment; each step below must be run by you with your accounts.

## 0. Secrets (generate once)
```bash
python3 -c "import secrets; print(secrets.token_urlsafe(48))"   # run once per secret
```
| Variable | Where | Notes |
|---|---|---|
| `NTE_ADMIN_PASSWORD` | Netlify **and** API | existing site password (≥24 chars); signs into both admin panels |
| `CONTENT_API_SECRET` | Netlify **and** API | ≥32 chars, same value in both |
| `SECRET_KEY` | API | ≥32 chars, unique |
| `BOT_INTERNAL_SECRET` | API **and** bot | ≥32 chars, same value |
| `BOT_TOKEN` | API **and** bot | from @BotFather; rotate with `/revoke` if it ever leaks |
| `WEBHOOK_SECRET` | bot | 32–256 chars `[A-Za-z0-9_-]` |
| `DATABASE_URL` / `POSTGRES_PASSWORD` | API | PostgreSQL connection |

The API refuses to start if a secret is missing, short or looks like a placeholder (`python -m apps.backend.manage check-config`).

## 1. Website (Netlify) — existing deployment, unchanged flow
1. Commit `existing-website/` to the repository Netlify already builds (same `netlify.toml`).
2. Netlify → Site configuration → Environment variables: add **`CONTENT_API_SECRET`** (scope: Functions). `NTE_ADMIN_PASSWORD` stays as is.
3. Deploy. Check: `curl https://nteuzb.netlify.app/api/content/v1/game.json` returns JSON; `/admin` still works;
   Functions → `sync-news` → "Run now" still succeeds.
Local check without Netlify: `cd existing-website && npm test` (builds, then runs the content-API and sync tests).

## 2. API + PostgreSQL
**Option A — Docker on a VPS** (2 GB RAM is enough):
```bash
cp .env.example .env    # fill in
docker compose up -d --build db api
docker compose exec api python -m apps.backend.manage migrate   # also runs automatically at startup
curl -s http://127.0.0.1:8000/api/v1/health
```
Put a TLS reverse proxy in front, e.g. Caddy: `api.example.uz { reverse_proxy 127.0.0.1:8000 }`.
**Option B — Render/Railway/Fly:** build from `Dockerfile`, start command
`uvicorn apps.backend.app.main:app --host 0.0.0.0 --port $PORT --proxy-headers --forwarded-allow-ips '*'`,
attach a managed PostgreSQL (Supabase works: use its *direct* connection string as `DATABASE_URL`).
**Run the notification worker on exactly one instance** (`ENABLE_WORKERS=1` there, `0` elsewhere). A DB lease also
prevents double sending. Rate limits are per process.

Admin panel: `https://api.example.uz/admin-panel/` → sign in with `NTE_ADMIN_PASSWORD`.

## 3. Bot (webhook)
```bash
docker compose up -d --build bot      # BOT_MODE=webhook, WEBHOOK_URL=https://bot.example.uz/telegram/webhook
```
Proxy `bot.example.uz` → `127.0.0.1:8081`. At startup the bot calls `setWebhook` (with `secret_token`),
`setMyCommands` and sets the menu button to the Mini App. Check: `GET /health` on the bot, then send `/start`.
Local development: `BOT_MODE=polling python -m apps.bot.main` (uses a separate test bot token ideally).

## 4. Mini App (Netlify, a separate site)
```bash
cd apps/miniapp
npm ci
API_URL=https://api.example.uz npm run build     # writes dist/ incl. _headers (CSP) and _redirects
npx netlify deploy --dir dist --prod              # or drag dist/ into Netlify Drop
```
Then: API `.env` → `MINI_APP_URL` and `CORS_ORIGINS` = the Mini App URL (restart API and bot).
BotFather → `/mybots` → bot → *Bot Settings* → *Configure Mini App* → *Enable Mini App* → URL. (The menu button
is also set automatically by the bot.) Open the bot in Telegram → "Mini App" button.

## Health checks
`GET /api/v1/health` (API: database + content cache), bot `GET /health`, website `GET /api/content/v1/game.json`.
Admin → *Sinxronizatsiya* shows last runs of every job and the site feed sizes.

## Backups
PostgreSQL: `docker compose exec db pg_dump -U nteuzb nteuzb | gzip > nteuzb-$(date +%F).sql.gz` daily (cron), keep 14.
Restore: `gunzip -c file.sql.gz | docker compose exec -T db psql -U nteuzb nteuzb`.
Game content lives in Netlify Blobs: export with `netlify blobs:list nteuzb-content` / `blobs:get`, or keep the
admin-entered records reproducible from the audit log.

## Troubleshooting
| Symptom | Check |
|---|---|
| API exits at start with "Configuration is not safe" | the listed variables; `manage check-config` |
| Mini App shows "Telegram ma’lumotlari tasdiqlanmadi" | API `BOT_TOKEN` must be the token of the bot that opens the Mini App; device clock |
| Mini App "Internet aloqasini tekshiring" | `CORS_ORIGINS` contains the exact Mini App origin; API reachable over HTTPS |
| Admin content saving: "CONTENT_API_SECRET sozlanmagan" / 401 | same secret on Netlify and API; Netlify redeployed after adding it; server clocks (±5 min) |
| Bot silent | `docker compose logs bot`; `getWebhookInfo` via Bot API; webhook URL must be HTTPS with a valid certificate |
| Notifications not sent | `ENABLE_WORKERS=1` on one API instance; Admin dashboard → Bildirishnomalar counts; users must have pressed /start |
