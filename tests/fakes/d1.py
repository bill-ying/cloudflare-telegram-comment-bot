"""D1-compatible test double backed by real sqlite3.

Applies the project's actual migration SQL (``migrations/0001_init.sql``) to an
in-memory SQLite database, then exposes the minimal D1 API surface the
application uses:

- ``.prepare(sql)`` → statement
- statement ``.bind(*args)`` → itself
- statement ``.first()`` → row dict or None
- statement ``.all()`` → D1Result dict (``{"results": [...], "success": True, "meta": {}}``)
- statement ``.run()`` → None
- ``.batch([...])`` → list of results

Because it is real SQLite, UNIQUE constraints, foreign keys and query
semantics behave exactly as in production D1 (D1 is SQLite).
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parents[2]
_MIGRATIONS = sorted((_ROOT / "migrations").glob("*.sql"))


class Statement:
    """Prepared statement with D1-style bind/first/all/run."""

    def __init__(self, conn: sqlite3.Connection, sql: str) -> None:
        self._conn = conn
        self._sql = sql
        self._params: tuple = ()

    def bind(self, *args: Any) -> Statement:
        if self._params:
            raise RuntimeError("D1 prepared statements must bind all values at once")
        self._params = tuple(args)
        return self

    def _rows(self) -> list[dict]:
        cur = self._conn.execute(self._sql, self._params)
        cols = [d[0] for d in cur.description] if cur.description else []
        rows = [dict(zip(cols, r)) for r in cur.fetchall()]
        self._conn.commit()
        return rows

    def first(self) -> dict | None:
        rows = self._rows()
        return rows[0] if rows else None

    def all(self) -> dict[str, Any]:
        return {"results": self._rows(), "success": True, "meta": {}}

    def run(self) -> None:
        self._rows()


class SqliteD1:
    """D1-compatible facade over an in-memory SQLite database."""

    def __init__(self, apply_migration: bool = True) -> None:
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = None
        if apply_migration:
            self.apply_migrations()

    def apply_migrations(self) -> None:
        for migration in _MIGRATIONS:
            self.conn.executescript(migration.read_text(encoding="utf-8"))
        self.conn.commit()

    def prepare(self, sql: str) -> Statement:
        return Statement(self.conn, sql)

    # --- Async Database protocol (used by the D1 adapter) ---------------
    # These bridge synchronous SQLite into async call sites; the production
    # D1Database adapter awaits the real binding.

    async def first(self, sql: str, *params: Any) -> dict | None:
        stmt = Statement(self.conn, sql).bind(*params)
        return stmt.first()

    async def all(self, sql: str, *params: Any) -> list[dict]:
        stmt = Statement(self.conn, sql).bind(*params)
        result = stmt.all()
        if isinstance(result, dict) and "results" in result:
            return result["results"]
        return result

    async def run(self, sql: str, *params: Any) -> Any:
        stmt = Statement(self.conn, sql).bind(*params)
        return stmt.run()

    async def batch(self, statements: list[Any]) -> Any:
        out: list[Any] = []
        for s in statements:
            if hasattr(s, "first"):
                out.append(s.first())
            else:
                out.append(None)
        return out

    # --- helpers for tests -------------------------------------------------
    def seed_user(
        self,
        telegram_id: int,
        username: str | None = None,
        pseudonym: str | None = None,
    ) -> str:
        import time as _t

        uid = f"user-{telegram_id}"
        now = int(_t.time())
        self.conn.execute(
            "INSERT OR IGNORE INTO users (id, telegram_id, username, pseudonym, first_seen, last_seen) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (uid, telegram_id, username, pseudonym, now, now),
        )
        self.conn.commit()
        return uid

    def seed_post(
        self,
        channel_id: int = -1001234567890,
        message_id: int = 42,
        ref: str = "postref0001",
        title: str | None = "Test post",
        comment_enabled: int = 1,
        locked: int = 0,
    ) -> str:
        import time as _t

        pid = f"post-{ref}"
        self.conn.execute(
            "INSERT OR IGNORE INTO posts (id, ref, channel_id, message_id, title, comment_enabled, locked, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                pid,
                ref,
                channel_id,
                message_id,
                title,
                comment_enabled,
                locked,
                int(_t.time()),
                int(_t.time()),
            ),
        )
        self.conn.commit()
        return pid

    def seed_comment(
        self,
        post_id: str,
        author_id: str,
        text: str,
        display_name: str,
        public_ref: str,
        parent_id: str | None = None,
        is_admin: int = 0,
        idempotency_key: str | None = None,
        status: int = 1,
    ) -> str:
        import time as _t

        cid = f"c-{public_ref}"
        now = int(_t.time())
        self.conn.execute(
            "INSERT INTO comments (id, post_id, author_id, parent_id, text, display_name, is_admin, "
            "status, idempotency_key, created_at, updated_at, public_ref) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                cid,
                post_id,
                author_id,
                parent_id,
                text,
                display_name,
                is_admin,
                status,
                idempotency_key,
                now,
                now,
                public_ref,
            ),
        )
        self.conn.commit()
        return cid
