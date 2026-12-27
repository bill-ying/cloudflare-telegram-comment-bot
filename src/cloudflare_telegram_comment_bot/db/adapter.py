"""D1 adapter contract and implementations.

Defines the asynchronous Database protocol and the D1Database adapter that
wraps the Cloudflare D1 binding (or any SQLite-backed D1-compatible
binding). The test double implements the same protocol.

The protocol and adapter are the single point of D1 access; all business
code goes through this layer.  No ad-hoc awaitable-or-sync guards
(_value, resolve, _await_value) appear in business code.
"""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable


def row_to_dict(row: Any) -> dict | None:
    """Convert a D1 row (dict, object with to_py, or Row-like) to a dict."""
    if row is None:
        return None
    if isinstance(row, dict):
        return dict(row)
    if hasattr(row, "to_py"):
        row = row.to_py()
    if isinstance(row, dict):
        return dict(row)
    if hasattr(row, "keys"):
        return {key: row[key] for key in row.keys()}
    return dict(row) if isinstance(row, dict) else None


def rows_to_dicts(result: Any) -> list[dict]:
    """Extract a list of row dicts from a D1 all() result (D1Result dict or list)."""
    if result is None:
        return []
    if isinstance(result, dict) and "results" in result:
        rows = result["results"]
    elif hasattr(result, "results"):
        rows = result.results
    else:
        rows = result
    out: list[dict] = []
    for row in rows or []:
        d = row_to_dict(row)
        if d is not None:
            out.append(d)
    return out


@runtime_checkable
class Database(Protocol):
    """Async protocol for D1 access.

    All business code depends on this protocol, not on the concrete
    Cloudflare binding or the test double directly.
    """

    async def first(self, sql: str, *params: Any) -> dict | None: ...

    async def all(self, sql: str, *params: Any) -> list[dict]: ...

    async def run(self, sql: str, *params: Any) -> Any: ...

    async def batch(self, statements: list[Any]) -> Any: ...


class D1Database:
    """Adapter that wraps the Cloudflare D1 binding.

    The sync/await duality of the underlying D1 binding is resolved
    here, at the adapter boundary only.
    """

    def __init__(self, d1: Any) -> None:
        self._d1 = d1

    def _statement(self, sql: str, params: tuple[Any, ...]) -> Any:
        stmt = self._d1.prepare(sql)
        # D1's bind() accepts the complete ordered parameter list for a
        # prepared statement. Bind once, including when the query has several
        # placeholders.
        return stmt.bind(*params) if params else stmt

    @staticmethod
    async def _await_if_needed(value: Any) -> Any:
        if hasattr(value, "__await__"):
            return await value
        return value

    async def first(self, sql: str, *params: Any) -> dict | None:
        stmt = self._statement(sql, tuple(params))
        row = await self._await_if_needed(stmt.first())
        return row_to_dict(row)

    async def all(self, sql: str, *params: Any) -> list[dict]:
        stmt = self._statement(sql, tuple(params))
        result = await self._await_if_needed(stmt.all())
        return rows_to_dicts(result)

    async def run(self, sql: str, *params: Any) -> Any:
        stmt = self._statement(sql, tuple(params))
        return await self._await_if_needed(stmt.run())

    async def batch(self, statements: list[Any]) -> Any:
        return await self._await_if_needed(self._d1.batch(statements))
