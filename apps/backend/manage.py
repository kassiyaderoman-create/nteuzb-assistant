"""Operational commands (run from the repository root):

    python -m apps.backend.manage migrate             apply database migrations
    python -m apps.backend.manage check-config        validate environment variables
    python -m apps.backend.manage create-admin NAME ROLE   create an Admin/Moderator account (password prompted)
"""

from __future__ import annotations

import getpass
import sys

from .app.config import ConfigError, load_settings
from .app.db import Database, utcnow
from .app.repositories.misc import audit
from .app.security.passwords import hash_password


def main(argv: list[str]) -> int:
    if not argv or argv[0] not in ("migrate", "check-config", "create-admin"):
        print(__doc__)
        return 2
    try:
        settings = load_settings()
    except ConfigError as error:
        print(error, file=sys.stderr)
        return 1
    if argv[0] == "check-config":
        print(f"OK — environment={settings.environment}, database={settings.database_url.split('://')[0]}")
        return 0
    db = Database(settings.database_url)
    applied = db.migrate()
    print("Applied migrations:", ", ".join(applied) or "none (up to date)")
    if argv[0] == "create-admin":
        if len(argv) != 3 or argv[2] not in ("admin", "moderator"):
            print("usage: create-admin USERNAME admin|moderator", file=sys.stderr)
            return 2
        password = getpass.getpass("Password (min 12 chars): ")
        if len(password) < 12:
            print("Password too short", file=sys.stderr)
            return 1
        db.run_sync(lambda c: c.execute("INSERT INTO admin_users (username, password_hash, role, created_at, created_by) "
                                        "VALUES (?, ?, ?, ?, 'cli')", (argv[1].lower(), hash_password(password), argv[2], utcnow())))
        db.run_sync(lambda c: audit(c, "cli", "superadmin", "admins.create", "admin_user", argv[1].lower()))
        print(f"Created {argv[2]} '{argv[1].lower()}'")
    db.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
