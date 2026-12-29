"""Domain events and subscribers (Observer pattern).

A comment creation publishes a ``CommentCreated`` event.  Subscribers
(admin notification) consume it.  Notification failures are swallowed
by the bus: they never roll back or lose the stored comment.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Awaitable, Callable

from ..telegram.api import TelegramClient

logger = logging.getLogger(__name__)


class CommentCreated:
    """Domain event describing a newly created comment or reply."""

    def __init__(
        self,
        comment: dict,
        post_ref: str,
        display_name: str,
        is_reply: bool,
    ) -> None:
        self.comment = comment
        self.post_ref = post_ref
        self.display_name = display_name
        self.is_reply = is_reply


class CommentEventBus:
    """Event bus that publishes domain events.

    The subscriber is called without blocking comment creation.
    If a ``ctx`` with ``waitUntil`` is provided (Cloudflare Workers),
    the coroutine is scheduled on the runtime's waitUntil; otherwise
    it is scheduled on the running event loop.
    """

    def __init__(self, subscriber: Callable[[CommentCreated], Awaitable[None]]) -> None:
        self._subscriber = subscriber

    def publish(self, event: CommentCreated, ctx: Any = None) -> None:
        async def _notify() -> None:
            try:
                await self._subscriber(event)
            except Exception:
                logger.exception("Comment notification subscriber failed")

        if ctx is not None and hasattr(ctx, "waitUntil"):
            notification = _notify()
            try:
                ctx.waitUntil(notification)
                return
            except Exception:
                notification.close()
                logger.exception(
                    "Could not schedule comment notification with waitUntil"
                )
        try:
            asyncio.get_running_loop().create_task(_notify())
        except RuntimeError:
            logger.error(
                "Could not schedule comment notification: no running event loop"
            )


class AdminCommentNotifier:
    """Observer that notifies the administrator about new comments.

    Notification failures must not lose the stored comment, so the
    event bus swallows exceptions from this subscriber.
    """

    def __init__(self, telegram: TelegramClient, admin_id: int) -> None:
        self._telegram = telegram
        self._admin_id = int(admin_id)

    async def __call__(self, event: CommentCreated) -> None:
        kind = "reply" if event.is_reply else "comment"
        text = str(event.comment.get("text", ""))[:500]
        message = (
            f"New {kind} on {event.post_ref} by {event.display_name}:\n"
            f"{text}\nComment ref: {event.comment.get('public_ref')}"
        )
        await self._telegram.send_message(chat_id=self._admin_id, text=message)
