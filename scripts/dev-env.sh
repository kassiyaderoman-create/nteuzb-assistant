#!/usr/bin/env bash
# Creates .env.local with freshly generated development secrets (never commit it).
set -euo pipefail
cd "$(dirname "$0")/.."
[ -f .env.local ] && { echo ".env.local already exists"; exit 0; }
gen() { python3 -c "import secrets; print(secrets.token_urlsafe($1))"; }
cat > .env.local <<ENV
ENVIRONMENT=development
SECRET_KEY=$(gen 48)
BOT_INTERNAL_SECRET=$(gen 36)
CONTENT_API_SECRET=$(gen 36)
NTE_ADMIN_PASSWORD=$(gen 24)
DATABASE_URL=sqlite:///./data/dev.sqlite3
SITE_URL=http://127.0.0.1:8888
PUBLIC_BASE_URL=http://127.0.0.1:8000
API_BASE_URL=http://127.0.0.1:8000
MINI_APP_URL=http://127.0.0.1:5173
BOT_TOKEN=
ENABLE_WORKERS=1
ENV
echo "Wrote .env.local (admin password inside). Keep it out of git."
