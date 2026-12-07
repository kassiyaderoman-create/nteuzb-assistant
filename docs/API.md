# API reference (`/api/v1`)

Machine-readable: `GET /api/v1/openapi.json` (OpenAPI 3.1). Errors always look like
`{"error": {"code": "...", "message": "<Uzbek text>", "details": ..., "request_id": "..."}}`.
List endpoints accept `page` (≥1) and `per_page` (≤100) and return `{items, page, per_page, total, pages}`.
Public endpoints: 240 req/min per IP. Responses with `X-Content-Stale: 1` were served from the last good copy.

## Public
| Method | Path | Notes |
|---|---|---|
| GET | `/health` | DB + content cache status (503 if DB down) |
| GET | `/news` | `q`, `category` (update, event, maintenance, announcement, community), `official`, `sort=newest\|oldest` |
| GET | `/news/{id}` | |
| GET | `/promocodes` | `status=active\|expired\|unverified\|all`; `reward` is always `null` (no source publishes it) |
| GET | `/characters` | `q`, `rank`, `element`, `sort=name`; `facets` |
| GET | `/characters/{id}` | parsed Uzbek profile, related Arcs and guides |
| GET | `/arcs` | `q`, `rank`, `type`, `sort=name`; `facets` |
| GET | `/arcs/{id}` | stats, effects, `recommended_for` characters |
| GET | `/guides` | `q`, `category=beginner\|city\|mission` |
| GET | `/guides/{id}` | steps with images |
| GET | `/videos` | `q`, `category=beginner\|official\|community\|mission` |
| GET | `/game/version` | version, active and all banners (Tashkent time) |
| GET | `/game/missions` | 380 quests + community mission videos, `q` |

## Mini App user (`Authorization: Bearer <token>`)
| Method | Path | Notes |
|---|---|---|
| POST | `/auth/telegram` | `{init_data}` → `{access_token, expires_at, is_new, user}`; 20/min per IP |
| GET / PATCH / DELETE | `/users/me` | PATCH refreshes the profile from fresh `init_data`; DELETE erases the account |
| GET / PATCH | `/users/me/preferences` | `news`, `promocodes`, `updates`, `announcements` |
| GET / POST | `/users/me/favorites` | `{item_type: news\|character\|arc\|guide\|video, item_id, title}` (max 500) |
| DELETE | `/users/me/favorites/{id}` | only your own (404 otherwise) |
| GET | `/users/me/notifications` | last 50 |
| POST | `/users/me/events` | anonymous-aggregate analytics |
| POST | `/feedback` | `{category, message}`; 5 per hour per user |

## Bot internal (`X-Bot-Secret`, server-to-server only — not under /api/v1)
`POST /internal/v1/users/upsert`, `GET /internal/v1/users/{tg}`, `GET|PATCH .../preferences`,
`GET|POST|DELETE .../favorites`, `POST .../feedback`, `POST .../events`, `POST .../bot-blocked`.

## Admin (cookie session; mutations need `X-CSRF-Token`)
| Method | Path | Min. role |
|---|---|---|
| POST | `/admin/login` `{password, username?}` | — (5 attempts / 15 min / IP) |
| POST | `/admin/logout`; GET `/admin/session` | Moderator |
| GET | `/admin/dashboard`, `/admin/analytics?days=7\|30\|90[&format=csv]` | Moderator |
| GET | `/admin/users?q=&status=`, `/admin/users/{id}` | Moderator |
| GET | `/admin/users.csv` | Admin |
| POST | `/admin/users/{id}/block` `{reason}`, `/admin/users/{id}/unblock` | Admin |
| GET | `/admin/content` (kinds + profile options), `/admin/content/{kind}`, `/admin/content/discovery` | Admin |
| POST / PUT / DELETE | `/admin/content/{kind}[/{id}]` — kinds: news, promos, videos, missions, links, profiles, banners; DELETE needs `?confirm=1` | Admin |
| GET | `/admin/sync-jobs` | Moderator |
| POST | `/admin/sync-jobs/{news\|catalog\|catalog-facts\|notify\|cache}/run` | Admin |
| GET / POST | `/admin/broadcasts` | Admin |
| GET | `/admin/broadcasts/{id}/preview` | Admin |
| POST | `/admin/broadcasts/{id}/confirm` `{confirm: true, scheduled_at?}` (second confirm → 409) | Admin |
| POST | `/admin/broadcasts/{id}/cancel` | Admin |
| POST | `/admin/notifications` — announcement to a preference group, created + confirmed in one step | Admin |
| GET / PATCH | `/admin/feedback`, `/admin/feedback/{id}` `{status, admin_note, reply}` (reply is sent through the bot) | Moderator |
| GET | `/admin/audit-logs` | Admin |
| GET / POST / PATCH | `/admin/admin-users[/{id}]` | SuperAdmin |

## Website content API (inside the existing Netlify site)
Public, read-only: `/api/content/v1/news.json`, `promocodes.json`, `videos.json`, `missions.json`,
`catalog/characters.json`, `catalog/arcs.json`, `game.json`.
Signed (HMAC-SHA256 over `METHOD\nPATH?QUERY\nTIMESTAMP_MS\nsha256(body)`, ±5 min, `CONTENT_API_SECRET`):
`GET admin/records?kind=`, `POST admin/records`, `GET admin/discovery`, `GET admin/status`, `POST admin/sync`.
