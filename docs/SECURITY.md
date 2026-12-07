# Security measures

* **Identity.** Mini App: Telegram initData HMAC verified server-side (official algorithm, `auth_date` required,
  ≤24 h, no future dates, duplicate fields rejected) → short-lived HS256 JWT (iss/aud/exp/nbf/typ checked,
  algorithm pinned; `alg=none` rejected), kept in memory, never in localStorage. No endpoint accepts a client-sent
  Telegram ID as identity (old `?telegram_id=` paths are gone; extra body fields → 422).
* **Authorization.** Per-user rows are always filtered by the token's user id (cross-user delete → 404).
  Admin routes check role permissions server-side on every request (Moderator < Admin < SuperAdmin).
* **Bot ↔ API.** `X-Bot-Secret` required in every environment, compared in constant time.
* **Website ↔ API.** HMAC-signed requests with a 5-minute window. Writes are validated by the website's own rules
  and are idempotent (client-chosen UUIDs), so replays cannot create duplicates.
* **Admin sessions.** Random 256-bit token in a `__Host-` cookie (HttpOnly, Secure, SameSite=Strict). Only its
  SHA-256 is stored. CSRF token header plus Origin check on every mutation. 8 h expiry. Password change or account
  deactivation ends sessions. Login: 5 tries / 15 min / IP, PBKDF2-SHA256 600k for named accounts, constant-cost
  check for unknown usernames. Every admin action goes to `audit_logs`.
* **Input/output.** Pydantic models with `extra=forbid` and length limits; 64 KB body limit (website signed
  endpoints 16 KB); parameterised SQL only (column names from fixed whitelists); Telegram HTML is escaped; the admin
  UI and Mini App never use `innerHTML`/`dangerouslySetInnerHTML`; CSV exports neutralise formula injection;
  only `https://` links are rendered as buttons.
* **Headers.** API: `default-src 'none'` CSP, nosniff, DENY framing, HSTS in production, `no-store` on private
  routes. Admin UI: `script-src 'self'` CSP. Mini App: CSP via `_headers`, framing limited to Telegram.
* **CORS.** Exact origins only (`*` rejected at startup); credentials not allowed.
* **Rate limits.** Public 240/min/IP, login 20/min/IP, user 120/min, favourites 60/min, feedback 5/h, admin 300/min;
  the bot throttles 20 updates/10 s per user. All per process.
* **Secrets.** Only from environment; the startup check rejects missing, short, repeated-character and placeholder
  values and secret reuse. `.env*` is git-ignored. Logs never include tokens (the Telegram client strips the token
  from error text).
* **Errors.** Consistent JSON errors with a request id; stack traces only in server logs.

Not covered (see REPORT.md): an automated dependency audit (pip-audit/npm audit need network) and
penetration testing against a deployed environment.

## Admin sign-in from Telegram (`/admin`)
- `/admin <password>` (SuperAdmin, `NTE_ADMIN_PASSWORD`) or `/admin <login> <password>` links the Telegram account once.
  The bot deletes that message immediately; attempts are limited to 5 per 15 minutes per Telegram account and audited.
- A bare `/admin` then returns a **single-use** link that expires in **2 minutes**. Opening it shows a confirm button
  (GET never signs in, so link previews/prefetchers cannot use it); the POST creates a normal admin session cookie.
- A link is revoked automatically when the password changes or the admin account is deactivated; `/admin uzish` unlinks.
- `/admin` is not listed in the bot's command menu.
