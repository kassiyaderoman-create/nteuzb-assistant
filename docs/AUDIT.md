# Phase 1 audit — NTEUZB website and assistant v0

Audited: `nteuzb-main.zip` and `nteuzb-assistant.zip` as uploaded on 2026-12-07.
Both originals are kept unchanged as the first commit of the delivery repository's history
(`Baseline: original archives`). The website archive was byte-identical to
`github.com/kassiyaderoman-create/nteuzb` at commit `73fe017`.

## 1. Existing website (`existing-website/`)

**Architecture.** Static pages in `dist/` (53 HTML pages, CSS, vanilla JS, ~400 images) plus one Netlify
Function `netlify/functions/site.mjs` that wraps a Worker-style handler (`worker/index.mjs`). The build
(`scripts/build-netlify.mjs` → `scripts/build.mjs`) inlines templates (`templates/*.html`), the curated JSON
files and selected HTML pages into `.netlify-site/worker.mjs`. Static files go to `.netlify-site/public`
with security headers copied from the worker into `_headers`.

**Dynamic routes served by the function.** `/`, `/index.html` (home with news, banner calendar, search `?q=`),
`/yangiliklar.html`, `/videolar.html`, `/jamoa.html`, `/personajlar.html`, `/arclar.html`, `/katalog.html?tur=&id=`,
`/personaj-*.html` (27 curated profiles + imported facts), `/promokodlar`, `/missiya-videolari.json`,
`/reyting-versiyasi.json`, `/admin` (GET/POST).

**Storage.** Netlify Blobs store `nteuzb-content` (strong consistency):
`promos/*`, `videos/*`, `missions/*`, `links/*`, `news/*`, `profiles/*`, `banners/*` (admin records, UUID keys),
`feed/official|telegram|steam|discovery` (news feeds), `feed/catalog-characters|catalog-arcs|catalog-facts`,
`admin-sessions/*`.

**Content sources.** Curated files `worker/news.json` (17 items), `catalog-curated.json` (27 characters, 53 Arcs with
Uzbek markup), `catalog-seed.json`, `banners.json`, `dist/mission-catalog.js` (380 quests, 11 illustrated guides,
8 mission videos) and the HTML pages themselves. External: nte.perfectworld.com (official news), Steam news API,
public `t.me/s/nteuzb`, Google News RSS (review queue only), nte.th.gl (catalog + facts).

**Scheduled jobs.** `sync-news` every 30 min, `sync-catalog` every 2 h, `sync-catalog-facts` hourly (8 entries per run).
All keep the last good copy when a source fails; the catalog job refuses suspiciously small results.

**Authentication.** `/admin` password from `NTE_ADMIN_PASSWORD` (≥24 chars), SHA-256 + constant-time compare,
random session id in a `__Host-nteuzb_admin` cookie (HttpOnly, Secure, SameSite=Strict, 8 h) stored in Blobs,
Origin check, 8 KB body limit, `form-action 'self'` CSP.

**Weaknesses found (website).** No login rate limiting on `/admin`; one shared password with no roles or audit
log; a leftover non-Netlify branch (`oai-authenticated-*` headers, chatgpt.site origin) that is inactive on Netlify;
`NTE_ADMIN_PASSWORD` is set only for the Production deploy context, so `/admin` answers 503 on Deploy Previews.
None of these was changed (outside this project's scope; the site works). Follow-ups are listed in `docs/REPORT.md`.

## 2. Assistant v0 (`legacy/assistant-v0/`)

A scaffold (FastAPI + SQLAlchemy + aiogram + React) that was never deployed. Findings:

| # | Problem | Files | Severity |
|---|---|---|---|
| 1 | `/api/users/me*` trusted `?telegram_id=` — anyone could read, change or delete any account (IDOR) | `api/users.py` | Critical |
| 2 | Feedback accepted `telegram_id` from the body (impersonation) | `api/feedback.py` | High |
| 3 | Bot→API secret checked only in production, non-constant-time compare, `is_new` always true | `api/internal.py` | High |
| 4 | Mini App login validated initData but issued no session; missing `auth_date` skipped the expiry check | `api/auth.py` | High |
| 5 | `ADMIN_TELEGRAM_IDS` read but never enforced; no admin endpoints | `core/config.py` | High |
| 6 | Weak defaults (`SECRET_KEY=change-me…`, DB password `password`) | `core/config.py`, `docker-compose.yml` | Medium |
| 7 | Content copied by hand into `seed.py` (goes stale; a second content system) | `services/seed.py` | Medium |
| 8 | Bot always called `http://localhost:8000` (`API_BASE_URL` not defined); errors silently swallowed | `bot/**` | Medium |

## 3. Integration strategy (implemented)

* The website's Blobs store stays the single source of truth. A read-only JSON **content API**
  (`/api/content/v1/*`) was added to the existing worker, built from the same functions the HTML pages use.
* Writes from the new admin panel go through a **signed** server-to-server endpoint that reuses the website's own
  `/admin` validation (`adminFields`), so both panels create identical records.
* The three sync jobs were moved unchanged into `netlify/lib/sync-jobs.mjs`; schedules are identical, plus a status
  record, an overlap lock and a signed manual trigger.
* All 16 pre-existing routes were rendered before and after the change and compared byte-for-byte: identical except
  one added footer line ("Telegram bot va Mini App").
* The v0 assistant was replaced (kept read-only in `legacy/`) by `apps/backend`, `apps/bot`, `apps/miniapp`.
