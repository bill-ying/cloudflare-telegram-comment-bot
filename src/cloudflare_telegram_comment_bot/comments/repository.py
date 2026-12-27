"""Comment repository (D1 access layer).

All methods use the :class:`~cloudflare_telegram_comment_bot.db.adapter.Database`
protocol.  Production code passes a
:class:`~cloudflare_telegram_comment_bot.db.adapter.D1Database` instance;
the test double implements the same protocol.
"""

from __future__ import annotations

import time

from .factory import EntityFactory

# Comment column selection used in multiple queries.
_COMMENT_COLS = (
    "c.id, c.post_id, c.author_id, c.parent_id, c.text, c.display_name, c.is_admin, "
    "c.status, c.idempotency_key, c.created_at, c.updated_at, c.public_ref, "
    "(SELECT p.public_ref FROM comments p WHERE p.id = c.parent_id) AS parent_ref"
)


class CommentRepository:
    """Repository implementing D1 SQL access."""

    def __init__(self, db) -> None:
        self._db = db

    # ---------- Users ----------

    async def upsert_user(self, telegram_id: int, username: str | None) -> dict:
        row = await self._db.first(
            "SELECT id, pseudonym FROM users WHERE telegram_id = ?",
            int(telegram_id),
        )
        now = int(time.time())
        if row:
            pseudonym = row["pseudonym"] or (
                "Member " + EntityFactory.pseudonym_token()
            )
            await self._db.run(
                "UPDATE users SET username = ?, pseudonym = ?, last_seen = ? WHERE id = ?",
                username,
                pseudonym,
                now,
                row["id"],
            )
            return {"id": row["id"], "pseudonym": pseudonym, "username": username}
        user_id = EntityFactory.new_user_id()
        pseudonym = "Member " + EntityFactory.pseudonym_token()
        await self._db.run(
            "INSERT INTO users (id, telegram_id, username, pseudonym, first_seen, last_seen) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            user_id,
            int(telegram_id),
            username,
            pseudonym,
            now,
            now,
        )
        return {"id": user_id, "pseudonym": pseudonym, "username": username}

    # ---------- Posts ----------

    async def resolve_post(self, channel_id: int, ref: str) -> dict | None:
        return await self._db.first(
            "SELECT id, ref, channel_id, message_id, title, comment_enabled, locked, created_at "
            "FROM posts WHERE ref = ? AND channel_id = ?",
            str(ref),
            int(channel_id),
        )

    async def resolve_post_by_id(self, post_id: str) -> dict | None:
        return await self._db.first(
            "SELECT id, ref, channel_id, message_id, title, comment_enabled, locked, created_at FROM posts WHERE id = ?",
            str(post_id),
        )

    async def find_post_by_message_id(
        self, channel_id: int, message_id: int
    ) -> dict | None:
        return await self._db.first(
            "SELECT id, ref FROM posts WHERE channel_id = ? AND message_id = ?",
            int(channel_id),
            int(message_id),
        )

    async def insert_post(
        self,
        post_id: str,
        ref: str,
        channel_id: int,
        message_id: int,
        title: str,
        now: int,
    ) -> None:
        await self._db.run(
            "INSERT INTO posts (id, ref, channel_id, message_id, title, comment_enabled, locked, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, 1, 0, ?, ?)",
            post_id,
            ref,
            int(channel_id),
            int(message_id),
            title,
            now,
            now,
        )

    async def upsert_channel_post(
        self, channel_id: int, message_id: int, title: str, now: int
    ) -> None:
        existing = await self.find_post_by_message_id(channel_id, message_id)
        if existing is not None:
            await self._db.run(
                "UPDATE posts SET title = ?, updated_at = ? WHERE channel_id = ? AND message_id = ?",
                title,
                int(now),
                int(channel_id),
                int(message_id),
            )
            return
        await self.insert_post(
            EntityFactory.new_post_id(),
            EntityFactory.new_post_ref(),
            channel_id,
            message_id,
            title,
            now,
        )

    async def find_comment_post_id_in_channel(
        self, public_ref: str, channel_id: int
    ) -> dict | None:
        return await self._db.first(
            "SELECT c.post_id FROM comments c JOIN posts p ON p.id = c.post_id "
            "WHERE c.public_ref = ? AND p.channel_id = ?",
            str(public_ref),
            int(channel_id),
        )

    # ---------- Comments ----------

    async def resolve_comment_by_ref(
        self, post_id: str, public_ref: str
    ) -> dict | None:
        return await self._db.first(
            f"SELECT {_COMMENT_COLS} FROM comments c WHERE c.post_id = ? AND c.public_ref = ?",
            str(post_id),
            str(public_ref),
        )

    async def find_comment_by_public_ref(self, public_ref: str) -> dict | None:
        return await self._db.first(
            f"SELECT {_COMMENT_COLS} FROM comments c WHERE c.public_ref = ?",
            str(public_ref),
        )

    async def find_comment_by_id_in_post(
        self, post_id: str, comment_id: str
    ) -> dict | None:
        return await self._db.first(
            f"SELECT {_COMMENT_COLS} FROM comments c WHERE c.id = ? AND c.post_id = ?",
            str(comment_id),
            str(post_id),
        )

    async def list_comments(
        self,
        post_id: str,
        limit: int = 50,
        before: int | None = None,
        before_ref: str | None = None,
    ) -> list[dict]:
        limit = max(1, min(int(limit), 200))
        if before is None:
            return await self._db.all(
                f"SELECT {_COMMENT_COLS} FROM comments c WHERE c.post_id = ? "
                "ORDER BY c.created_at DESC, c.public_ref DESC LIMIT ?",
                str(post_id),
                limit,
            )
        return await self._db.all(
            f"SELECT {_COMMENT_COLS} FROM comments c WHERE c.post_id = ? AND "
            "(c.created_at < ? OR (c.created_at = ? AND c.public_ref < ?)) "
            "ORDER BY c.created_at DESC, c.public_ref DESC LIMIT ?",
            str(post_id),
            int(before),
            int(before),
            str(before_ref or "~"),
            limit,
        )

    async def find_comment_by_idempotency_key(self, key: str) -> dict | None:
        return await self._db.first(
            f"SELECT {_COMMENT_COLS} FROM comments c WHERE c.idempotency_key = ?",
            str(key),
        )

    async def insert_comment(
        self,
        post_id: str,
        author_id: str,
        text: str,
        display_name: str,
        is_admin: bool,
        parent_id: str | None = None,
        scoped_idempotency_key: str | None = None,
    ) -> dict:
        comment_id = EntityFactory.new_comment_id()
        public_ref = EntityFactory.new_public_ref()
        now = int(time.time())
        await self._db.run(
            "INSERT INTO comments (id, post_id, author_id, parent_id, text, display_name, is_admin, "
            "status, idempotency_key, created_at, updated_at, public_ref) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?)",
            comment_id,
            str(post_id),
            str(author_id),
            parent_id,
            text,
            display_name,
            int(is_admin),
            scoped_idempotency_key,
            now,
            now,
            public_ref,
        )
        result = await self._db.first(
            f"SELECT {_COMMENT_COLS} FROM comments c WHERE c.id = ?",
            comment_id,
        )
        if result is None:
            raise RuntimeError("comment insert did not return a row")
        return result

    async def moderate_comment(self, public_ref: str, status: int) -> dict | None:
        row = await self._db.first(
            "SELECT id FROM comments WHERE public_ref = ?", str(public_ref)
        )
        if row is None:
            return None
        await self._db.run(
            "UPDATE comments SET status = ?, updated_at = ? WHERE id = ?",
            int(status),
            int(time.time()),
            row["id"],
        )
        return await self._db.first(
            f"SELECT {_COMMENT_COLS} FROM comments c WHERE c.id = ?", row["id"]
        )

    async def set_post_locked(self, post_id: str, locked: bool) -> None:
        await self._db.run(
            "UPDATE posts SET locked = ?, updated_at = ? WHERE id = ?",
            int(locked),
            int(time.time()),
            str(post_id),
        )

    async def set_comments_enabled(self, post_id: str, enabled: bool) -> None:
        await self._db.run(
            "UPDATE posts SET comment_enabled = ?, updated_at = ? WHERE id = ?",
            int(enabled),
            int(time.time()),
            str(post_id),
        )

    # ---------- Rate limiting ----------

    async def check_rate_limit(
        self, author_id: str, limit: int = 5, window_seconds: int = 60
    ) -> bool:
        now = int(time.time())
        cutoff = now - max(1, int(window_seconds))
        await self._db.run(
            "DELETE FROM comment_rate_limits WHERE author_id = ? AND created_at <= ?",
            str(author_id),
            cutoff,
        )
        row = await self._db.first(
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

    # ---------- Config ----------

    async def get_config(self, key: str) -> dict | None:
        return await self._db.first("SELECT key, value FROM config WHERE key = ?", key)

    async def set_config(self, key: str, value: str) -> None:
        await self._db.run(
            "INSERT INTO config (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            key,
            value,
        )

    # ---------- Webhook idempotency ----------

    async def claim_webhook_update(self, update_id: int) -> bool:
        """Return True if this update was newly claimed for processing."""
        existing = await self._db.first(
            "SELECT 1 FROM webhook_updates WHERE update_id = ?", int(update_id)
        )
        if existing:
            return False
        await self._db.run(
            "INSERT INTO webhook_updates (update_id, processed_at) VALUES (?, ?)",
            int(update_id),
            int(time.time()),
        )
        return True

    async def release_webhook_update(self, update_id: int) -> None:
        await self._db.run(
            "DELETE FROM webhook_updates WHERE update_id = ?", int(update_id)
        )

    # ---------- Admin helpers ----------

    async def list_recent_admin_comments(self, limit: int = 10) -> list[dict]:
        return await self._db.all(
            "SELECT c.public_ref, c.display_name, c.text, u.telegram_id "
            "FROM comments c JOIN users u ON u.id = c.author_id "
            "WHERE c.status = 1 ORDER BY c.created_at DESC LIMIT ?",
            limit,
        )

    async def count_comments(self) -> int:
        row = await self._db.first("SELECT COUNT(*) AS n FROM comments")
        return row["n"] if row else 0
