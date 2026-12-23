"""D1 database access helpers and schema setup.

All functions are synchronous in style but tolerate awaitable results from the
Cloudflare D1 binding (the Python Workers runtime may expose D1 methods either
synchronously or as awaitables depending on the wrangler version), so callers
use :func:`resolve` to obtain the underlying value.
"""

from __future__ import annotations

import asyncio
import sqlite3
from collections.abc import Awaitable
from typing import Any

TombstoneText = "Comment removed by admin"


def resolve(value: Any) -> Any:
    """Return ``value``, awaiting it first if it is awaitable.

    Works in both async and sync contexts — if called from an async function,
    the caller should await this result; but for sync callers (like unit tests
    using the fake D1), this unwraps awaitables synchronously.
    """
    if isinstance(value, Awaitable) or hasattr(value, "__await__"):
        try:
            asyncio.get_running_loop()
            # We're in an async context — can't block. Return the awaitable
            # so the caller must await it.
            return value
        except RuntimeError:
            # No running loop — sync context, safe to run to completion.
            return asyncio.run(value)
    return value


def statement_first(db: Any, sql: str, *params: Any) -> Any:
    """Execute a query expecting at most one row, returned as a dict-like row."""
    stmt = db.prepare(sql)
    for p in params:
        stmt = stmt.bind(p)
    return resolve(stmt.first())


def statement_all(db: Any, sql: str, *params: Any) -> list[Any]:
    """Execute a query returning zero or more rows."""
    stmt = db.prepare(sql)
    for p in params:
        stmt = stmt.bind(p)
    return resolve(stmt.all())


def statement_run(db: Any, sql: str, *params: Any) -> Any:
    """Execute a mutating statement (INSERT/UPDATE/DELETE)."""
    stmt = db.prepare(sql)
    for p in params:
        stmt = stmt.bind(p)
    return resolve(stmt.run())


def statement_batch(db: Any, statements: list[Any]) -> Any:
    """Execute several prepared statements in one round trip."""
    return resolve(db.batch(statements))


def dict_row(row: Any) -> dict[str, Any] | None:
    """Convert a D1 row object to a plain dict, or None if missing."""
    if row is None:
        return None
    if isinstance(row, dict):
        return dict(row)
    data = dict(row) if hasattr(row, "items") else None
    if data is None:
        # sqlite3.Row-like fallback
        try:
            return {k: row[k] for k in row.keys()}  # type: ignore[attr-defined]
        except Exception:
            return None
    return data


# --- Local development fallback (SQLite file) ------------------------------

# Used only when running outside the Workers runtime without a D1 binding
# (for example the local dev server). Production uses the D1 binding instead.

_local_connection: sqlite3.Connection | None = None


def local_conn(path: str = ":memory:") -> sqlite3.Connection:
    global _local_connection
    if _local_connection is None:
        _local_connection = sqlite3.connect(path)
        _local_connection.row_factory = sqlite3.Row
        with open("migrations/0001_init.sql", "r", encoding="utf-8") as fh:
            _local_connection.executescript(fh.read())
        _local_connection.commit()
    return _local_connection
