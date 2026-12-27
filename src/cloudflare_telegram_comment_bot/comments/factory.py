"""Entity factories.

Single source of truth for ID formats, public references, pseudonyms and
scoped idempotency keys.  All code goes through this class rather than
inlining ``secrets.token_urlsafe`` calls.
"""

from __future__ import annotations

import secrets


class EntityFactory:
    """Creates internal IDs, public references, pseudonyms and scoped keys."""

    @staticmethod
    def new_user_id() -> str:
        return "u_" + secrets.token_urlsafe(18)

    @staticmethod
    def new_comment_id() -> str:
        return "c_" + secrets.token_urlsafe(18)

    @staticmethod
    def new_public_ref() -> str:
        return "ref_" + secrets.token_urlsafe(18)

    @staticmethod
    def new_post_id() -> str:
        return "p_" + secrets.token_urlsafe(18)

    @staticmethod
    def new_post_ref() -> str:
        return secrets.token_urlsafe(18)

    @staticmethod
    def pseudonym_token() -> str:
        return secrets.token_urlsafe(5)

    @staticmethod
    def new_idempotency_key() -> str:
        return secrets.token_urlsafe(16)

    @staticmethod
    def scoped_idempotency_key(
        post_id: str, author_id: str, key: str | None = None
    ) -> str:
        if key:
            return f"{post_id}:{author_id}:{key}"
        return f"{post_id}:{author_id}:{secrets.token_urlsafe(32)}"
