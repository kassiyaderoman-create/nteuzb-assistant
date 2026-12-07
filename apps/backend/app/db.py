"""Database access for SQLite (local, tests) and PostgreSQL (production).

Repositories write plain parameterised SQL with `?` placeholders; the
PostgreSQL connection converts them to `%s`. Values are never formatted into
SQL strings. Every unit of work runs in a worker thread inside one transaction,
so blocking drivers never stall the event loop.
"""

from __future__ import annotations

import logging
import re
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator, Sequence, TypeVar

import anyio

log = logging.getLogger("nteuzb.db")
T = TypeVar("T")
MIGRATIONS = Path(__file__).with_name("migrations")


def utcnow() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


class Conn:
    """Thin cursor wrapper returning dict rows for both drivers."""

    def __init__(self, raw: Any, dialect: str) -> None:
        self.raw = raw
        self.dialect = dialect

    def _sql(self, sql: str) -> str:
        return sql.replace("?", "%s") if self.dialect == "postgres" else sql

    def execute(self, sql: str, params: Sequence[Any] = ()) -> Any:
        cursor = self.raw.cursor()
        cursor.execute(self._sql(sql), tuple(params))
        return cursor

    def one(self, sql: str, params: Sequence[Any] = ()) -> dict[str, Any] | None:
        cursor = self.execute(sql, params)
        row = cursor.fetchone()
        return self._row(cursor, row) if row is not None else None

    def all(self, sql: str, params: Sequence[Any] = ()) -> list[dict[str, Any]]:
        cursor = self.execute(sql, params)
        return [self._row(cursor, row) for row in cursor.fetchall()]

    def scalar(self, sql: str, params: Sequence[Any] = ()) -> Any:
        row = self.one(sql, params)
        return next(iter(row.values())) if row else None

    @staticmethod
    def _row(cursor: Any, row: Any) -> dict[str, Any]:
        if isinstance(row, dict):
            return dict(row)
        return {column[0]: value for column, value in zip(cursor.description, row)}


class Database:
    def __init__(self, url: str) -> None:
        self.url = url
        self.dialect = "postgres" if url.startswith(("postgresql://", "postgres://")) else "sqlite"
        self._lock = threading.Lock()
        self._sqlite: sqlite3.Connection | None = None
        self._pool: Any = None
        if self.dialect == "sqlite":
            path = url.removeprefix("sqlite:///")
            if path != ":memory:":
                Path(path).parent.mkdir(parents=True, exist_ok=True)
            self._sqlite = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
            self._sqlite.execute("PRAGMA foreign_keys = ON")
            self._sqlite.execute("PRAGMA busy_timeout = 5000")
            if path != ":memory:":
                self._sqlite.execute("PRAGMA journal_mode = WAL")
        else:  # pragma: no cover - needs psycopg + a PostgreSQL server
            from psycopg_pool import ConnectionPool  # type: ignore[import-not-found]

            self._pool = ConnectionPool(url, min_size=1, max_size=10, open=True)

    @contextmanager
    def _connection(self) -> Iterator[Conn]:
        if self.dialect == "sqlite":
            assert self._sqlite is not None
            with self._lock:
                self._sqlite.execute("BEGIN IMMEDIATE")
                try:
                    yield Conn(self._sqlite, "sqlite")
                    self._sqlite.execute("COMMIT")
                except BaseException:
                    self._sqlite.execute("ROLLBACK")
                    raise
        else:  # pragma: no cover
            with self._pool.connection() as raw:  # commits on success, rolls back on error
                yield Conn(raw, "postgres")

    def run_sync(self, work: Callable[[Conn], T]) -> T:
        with self._connection() as conn:
            return work(conn)

    async def run(self, work: Callable[[Conn], T]) -> T:
        return await anyio.to_thread.run_sync(self.run_sync, work)

    async def ping(self) -> bool:
        try:
            return await self.run(lambda c: c.scalar("SELECT 1")) == 1
        except Exception:  # noqa: BLE001 - health check reports, never raises
            log.exception("Database ping failed")
            return False

    def migrate(self) -> list[str]:
        """Apply migrations/NNNN_*.sql in order; returns the names applied now."""
        applied_now: list[str] = []
        identity = "INTEGER PRIMARY KEY AUTOINCREMENT" if self.dialect == "sqlite" else "BIGSERIAL PRIMARY KEY"

        def work(conn: Conn) -> None:
            conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations (name TEXT PRIMARY KEY, applied_at TEXT NOT NULL)")
            done = {row["name"] for row in conn.all("SELECT name FROM schema_migrations")}
            for path in sorted(MIGRATIONS.glob("[0-9][0-9][0-9][0-9]_*.sql")):
                if path.name in done:
                    continue
                script = path.read_text(encoding="utf-8").replace("{{IDENTITY}}", identity)
                for statement in [part.strip() for part in re.split(r";\s*\n", script) if part.strip()]:
                    conn.execute(statement)
                conn.execute("INSERT INTO schema_migrations (name, applied_at) VALUES (?, ?)", (path.name, utcnow()))
                applied_now.append(path.name)

        self.run_sync(work)
        return applied_now

    def close(self) -> None:
        if self._sqlite is not None:
            self._sqlite.close()
        if self._pool is not None:  # pragma: no cover
            self._pool.close()
