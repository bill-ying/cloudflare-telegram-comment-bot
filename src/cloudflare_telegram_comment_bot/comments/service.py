"""Comment service (orchestration layer).

Orchestrates the repository and the display-name strategy.  Business
rules live here; raw SQL lives in the repository.
"""

from __future__ import annotations

from typing import Any

from ..identity import PseudonymOnly, UsernameOrPseudonym
from .factory import EntityFactory
from .repository import CommentRepository

TOMBSTONE_TEXT = "Comment removed by admin"


class CommentService:
    """Orchestrates comment CRUD, idempotency, moderation and display names."""

    def __init__(
        self,
        repo: CommentRepository,
        identity_strategy: Any | None = None,
    ) -> None:
        self._repo = repo
        self._identity = identity_strategy or UsernameOrPseudonym()

    # ---------- Users ----------

    async def upsert_user(self, telegram_id: int, username: str | None) -> dict:
        return await self._repo.upsert_user(telegram_id, username)

    # ---------- Posts ----------

    async def resolve_post(self, channel_id: int, ref: str) -> dict | None:
        return await self._repo.resolve_post(channel_id, ref)

    # ---------- Comments ----------

    async def create_comment(
        self,
        post_id: str,
        author_id: str,
        text: str,
        display_name: str,
        is_admin: bool = False,
        parent_id: str | None = None,
        idempotency_key: str | None = None,
    ) -> tuple[dict, bool]:
        """Create a comment.  Returns (comment, created)."""
        scoped_key = (
            f"{post_id}:{author_id}:{idempotency_key}"
            if idempotency_key
            else EntityFactory.scoped_idempotency_key(post_id, author_id)
        )
        existing = await self._repo.find_comment_by_idempotency_key(scoped_key)
        if existing:
            return existing, False

        if parent_id:
            parent = await self._repo.find_comment_by_id_in_post(post_id, parent_id)
            if parent is None:
                raise ValueError("parent comment not found in discussion")
            if parent.get("parent_id") is not None:
                raise ValueError("nested replies are not supported")

        comment = await self._repo.insert_comment(
            post_id,
            author_id,
            text,
            display_name,
            is_admin,
            parent_id=parent_id,
            scoped_idempotency_key=scoped_key,
        )
        return comment, True

    async def list_comments(
        self,
        post_id: str,
        limit: int = 50,
        before: int | None = None,
        before_ref: str | None = None,
    ) -> list[dict]:
        return await self._repo.list_comments(post_id, limit, before, before_ref)

    async def moderate(self, public_ref: str, action: str) -> dict | None:
        if action == "hide":
            return await self._repo.moderate_comment(public_ref, 0)
        if action == "restore":
            return await self._repo.moderate_comment(public_ref, 1)
        raise ValueError("unknown moderation action")

    async def set_post_locked(self, post_id: str, locked: bool) -> None:
        await self._repo.set_post_locked(post_id, locked)

    async def set_comments_enabled(self, post_id: str, enabled: bool) -> None:
        await self._repo.set_comments_enabled(post_id, enabled)

    # ---------- display names ----------

    def display_name_for(
        self,
        user: dict,
        is_admin: bool = False,
        config=None,
        admin_display_name: str | None = None,
    ) -> str:
        """Determine the public display name using the identity strategy."""
        if is_admin:
            if admin_display_name is not None:
                return admin_display_name
            if config is not None:
                return config.admin_display_name
            return "Channel Admin"
        mode = (
            getattr(config, "public_identity_mode", None)
            if config is not None
            else None
        ) or "username_or_pseudonym"
        if mode == "pseudonym_only":
            strategy = PseudonymOnly()
        else:
            strategy = UsernameOrPseudonym()
        return strategy.format(user)


def comment_public_view(comment: dict) -> dict:
    """Public (safe) projection of a comment row."""
    hidden = comment.get("status", 1) == 0
    return {
        "ref": comment.get("public_ref"),
        "author": comment.get("display_name"),
        "text": TOMBSTONE_TEXT if hidden else comment.get("text"),
        "isAdmin": bool(comment.get("is_admin", 0)),
        "createdAt": int(comment.get("created_at") or 0),
        "parentRef": comment.get("parent_ref"),
        "hidden": hidden,
    }
