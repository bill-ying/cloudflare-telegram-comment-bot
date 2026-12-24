"""Async, parameterized D1 comment repository (also works with SQLite tests)."""

from __future__ import annotations

import secrets
import time
from typing import Any

TombstoneText = "Comment removed by admin"


async def _value(value: Any) -> Any:
    return await value if hasattr(value, "__await__") else value


def _mapping(value: Any) -> dict:
    if isinstance(value, dict):
        return value
    if hasattr(value, "to_py"):
        value = value.to_py()
    if isinstance(value, dict):
        return value
    if hasattr(value, "items"):
        return dict(value.items())
    if hasattr(value, "keys"):
        return {key: value[key] for key in value.keys()}
    return dict(value)


async def _first(db: Any, sql: str, *params: Any) -> dict | None:
    stmt = db.prepare(sql).bind(*params)
    row = await _value(stmt.first())
    return _mapping(row) if row is not None else None


def _extract_rows(result: Any) -> list[dict]:
    if result is None:
        return []
    if hasattr(result, "to_py"):
        result = result.to_py()
    if isinstance(result, dict) and "results" in result:
        rows = result["results"]
    elif hasattr(result, "results"):
        rows = result.results
    else:
        rows = result
    return [_mapping(row) for row in (rows or [])]


async def _all(db: Any, sql: str, *params: Any) -> list[dict]:
    stmt = db.prepare(sql).bind(*params)
    return _extract_rows(await _value(stmt.all()))


async def _run(db: Any, sql: str, *params: Any) -> Any:
    return await _value(db.prepare(sql).bind(*params).run())


def _now() -> int:
    return int(time.time())


async def upsert_user(db: Any, telegram_id: int, username: str | None) -> dict:
    row = await _first(
        db, "SELECT id, pseudonym FROM users WHERE telegram_id = ?", int(telegram_id)
    )
    now = _now()
    if row:
        pseudonym = row["pseudonym"] or ("Member " + secrets.token_urlsafe(5))
        await _run(
            db,
            "UPDATE users SET username = ?, pseudonym = ?, last_seen = ? WHERE id = ?",
            username,
            pseudonym,
            now,
            row["id"],
        )
        return {"id": row["id"], "pseudonym": pseudonym, "username": username}
    user_id = "u_" + secrets.token_urlsafe(18)
    pseudonym = "Member " + secrets.token_urlsafe(5)
    await _run(
        db,
        "INSERT INTO users (id, telegram_id, username, pseudonym, first_seen, last_seen) VALUES (?, ?, ?, ?, ?, ?)",
        user_id,
        int(telegram_id),
        username,
        pseudonym,
        now,
        now,
    )
    return {"id": user_id, "pseudonym": pseudonym, "username": username}


async def resolve_post(db: Any, channel_id: int, ref: str) -> dict | None:
    return await _first(
        db,
        "SELECT id, ref, channel_id, message_id, title, comment_enabled, locked, created_at "
        "FROM posts WHERE ref = ? AND channel_id = ?",
        str(ref),
        int(channel_id),
    )


async def resolve_post_by_id(db: Any, post_id: str) -> dict | None:
    return await _first(
        db,
        "SELECT id, ref, channel_id, message_id, title, comment_enabled, locked, created_at FROM posts WHERE id = ?",
        str(post_id),
    )


_COMMENT_COLS = (
    "c.id, c.post_id, c.author_id, c.parent_id, c.text, c.display_name, c.is_admin, "
    "c.status, c.idempotency_key, c.created_at, c.updated_at, c.public_ref, "
    "(SELECT p.public_ref FROM comments p WHERE p.id = c.parent_id) AS parent_ref"
)


async def resolve_comment_by_ref(db: Any, post_id: str, public_ref: str) -> dict | None:
    return await _first(
        db,
        f"SELECT {_COMMENT_COLS} FROM comments c WHERE c.post_id = ? AND c.public_ref = ?",
        str(post_id),
        str(public_ref),
    )


async def create_comment(
    db: Any,
    post_id: str,
    author_id: str,
    text: str,
    display_name: str,
    is_admin: bool = False,
    parent_id: str | None = None,
    idempotency_key: str | None = None,
) -> tuple[dict, bool]:
    scoped_key = (
        f"{post_id}:{author_id}:{idempotency_key}"
        if idempotency_key
        else secrets.token_urlsafe(32)
    )
    existing = await _first(
        db,
        f"SELECT {_COMMENT_COLS} FROM comments c WHERE c.idempotency_key = ?",
        scoped_key,
    )
    if existing:
        return existing, False
    if parent_id:
        parent = await _first(
            db,
            "SELECT parent_id FROM comments WHERE id = ? AND post_id = ?",
            str(parent_id),
            str(post_id),
        )
        if parent is None:
            raise ValueError("parent comment not found in discussion")
        if parent["parent_id"] is not None:
            raise ValueError("nested replies are not supported")
    now = _now()
    comment_id = "c_" + secrets.token_urlsafe(18)
    public_ref = secrets.token_urlsafe(18)
    try:
        await _run(
            db,
            "INSERT INTO comments (id, post_id, author_id, parent_id, text, display_name, is_admin, status, "
            "idempotency_key, created_at, updated_at, public_ref) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?)",
            comment_id,
            str(post_id),
            str(author_id),
            parent_id,
            text,
            display_name,
            int(is_admin),
            scoped_key,
            now,
            now,
            public_ref,
        )
    except Exception:
        if idempotency_key:
            existing = await _first(
                db,
                f"SELECT {_COMMENT_COLS} FROM comments c WHERE c.idempotency_key = ?",
                scoped_key,
            )
            if existing:
                return existing, False
        raise
    result = await _first(
        db, f"SELECT {_COMMENT_COLS} FROM comments c WHERE c.id = ?", comment_id
    )
    if result is None:
        raise RuntimeError("comment insert did not return a row")
    return result, True


async def check_rate_limit(
    db: Any, author_id: str, limit: int = 5, window_seconds: int = 60
) -> bool:
    """Allow a bounded number of successful creation attempts per minute."""
    now = _now()
    cutoff = now - max(1, int(window_seconds))
    await _run(
        db,
        "DELETE FROM comment_rate_limits WHERE author_id = ? AND created_at <= ?",
        str(author_id),
        now - 86400,
    )
    row = await _first(
        db,
        "INSERT INTO comment_rate_limits (author_id, created_at) "
        "SELECT ?, ? WHERE (SELECT COUNT(*) FROM comment_rate_limits "
        "WHERE author_id = ? AND created_at > ?) < ? RETURNING created_at",
        str(author_id),
        now,
        str(author_id),
        cutoff,
        max(1, int(limit)),
    )
    return row is not None


async def list_comments(
    db: Any,
    post_id: str,
    limit: int = 50,
    before: int | None = None,
    before_ref: str | None = None,
) -> list[dict]:
    limit = max(1, min(int(limit), 100))
    if before is None:
        return await _all(
            db,
            f"SELECT {_COMMENT_COLS} FROM comments c WHERE c.post_id = ? "
            "ORDER BY c.created_at DESC, c.public_ref DESC LIMIT ?",
            str(post_id),
            limit,
        )
    return await _all(
        db,
        f"SELECT {_COMMENT_COLS} FROM comments c WHERE c.post_id = ? AND "
        "(c.created_at < ? OR (c.created_at = ? AND c.public_ref < ?)) "
        "ORDER BY c.created_at DESC, c.public_ref DESC LIMIT ?",
        str(post_id),
        int(before),
        int(before),
        str(before_ref or "~"),
        limit,
    )


async def _fetch_comment(db: Any, comment_id: str) -> dict | None:
    return await _first(
        db, f"SELECT {_COMMENT_COLS} FROM comments c WHERE c.id = ?", str(comment_id)
    )


async def moderate_comment(db: Any, public_ref: str, action: str) -> dict | None:
    row = await _first(
        db, "SELECT id FROM comments WHERE public_ref = ?", str(public_ref)
    )
    if row is None:
        return None
    if action == "hide":
        await _run(
            db,
            "UPDATE comments SET status = 0, updated_at = ? WHERE id = ?",
            _now(),
            row["id"],
        )
    elif action == "restore":
        await _run(
            db,
            "UPDATE comments SET status = 1, updated_at = ? WHERE id = ?",
            _now(),
            row["id"],
        )
    else:
        raise ValueError("unknown moderation action")
    return await _fetch_comment(db, row["id"])


async def set_post_locked(db: Any, post_id: str, locked: bool) -> None:
    await _run(
        db,
        "UPDATE posts SET locked = ?, updated_at = ? WHERE id = ?",
        int(locked),
        _now(),
        str(post_id),
    )


async def set_comments_enabled(db: Any, post_id: str, enabled: bool) -> None:
    await _run(
        db,
        "UPDATE posts SET comment_enabled = ?, updated_at = ? WHERE id = ?",
        int(enabled),
        _now(),
        str(post_id),
    )
