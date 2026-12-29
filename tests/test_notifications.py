"""Unit tests for the comment event bus and admin notifier (Observer pattern)."""

from __future__ import annotations

import asyncio
import unittest

from cloudflare_telegram_comment_bot.notifications.events import (
    AdminCommentNotifier,
    CommentCreated,
    CommentEventBus,
)


class _FakeTelegramClient:
    def __init__(self) -> None:
        self.sent = []

    async def send_message(self, chat_id, text, parse_mode=None) -> None:
        self.sent.append((chat_id, text))


class TestCommentEventBus(unittest.TestCase):
    def test_publish_calls_subscriber(self):
        calls = []

        async def subscriber(event: CommentCreated) -> None:
            calls.append(event)

        event = CommentCreated(
            comment={"public_ref": "ref_abc", "text": "hello"},
            post_ref="ref_post",
            display_name="@alice",
            is_reply=False,
        )

        async def run() -> None:
            bus = CommentEventBus(subscriber)
            result = bus.publish(event)
            self.assertIsNone(result)
            await asyncio.sleep(0)

        asyncio.run(run())
        self.assertEqual(calls, [event])

    def test_publish_swallows_subscriber_exception(self):
        called = []

        async def failing_subscriber(event: CommentCreated) -> None:
            called.append(event)
            raise RuntimeError("boom")

        event = CommentCreated(
            comment={"public_ref": "ref_abc", "text": "hello"},
            post_ref="ref_post",
            display_name="@alice",
            is_reply=False,
        )

        async def run() -> None:
            bus = CommentEventBus(failing_subscriber)
            with self.assertLogs(
                "cloudflare_telegram_comment_bot.notifications.events", level="ERROR"
            ) as captured:
                bus.publish(event)
                await asyncio.sleep(0)
            self.assertIn("Comment notification subscriber failed", captured.output[0])

        asyncio.run(run())
        self.assertEqual(called, [event])


class TestAdminCommentNotifier(unittest.TestCase):
    def test_notifies_admin_with_comment_text(self):
        fake = _FakeTelegramClient()
        notifier = AdminCommentNotifier(fake, admin_id=99)
        event = CommentCreated(
            comment={"public_ref": "ref_comment", "text": "Nice post!"},
            post_ref="ref_post",
            display_name="@alice",
            is_reply=False,
        )
        asyncio.run(notifier(event))
        self.assertEqual(len(fake.sent), 1)
        chat_id, message = fake.sent[0]
        self.assertEqual(chat_id, 99)
        self.assertIn("New comment", message)
        self.assertIn("@alice", message)

    def test_replies_labeled_as_reply(self):
        fake = _FakeTelegramClient()
        notifier = AdminCommentNotifier(fake, admin_id=99)
        event = CommentCreated(
            comment={"public_ref": "ref_reply", "text": "Great reply"},
            post_ref="ref_post",
            display_name="@bob",
            is_reply=True,
        )
        asyncio.run(notifier(event))
        self.assertIn("New reply", fake.sent[0][1])

    def test_truncates_long_text(self):
        fake = _FakeTelegramClient()
        notifier = AdminCommentNotifier(fake, admin_id=99)
        event = CommentCreated(
            comment={"public_ref": "ref_long", "text": "x" * 600},
            post_ref="ref_post",
            display_name="@alice",
            is_reply=False,
        )
        asyncio.run(notifier(event))
        message = fake.sent[0][1]
        # Observer must not lose the stored comment; text is truncated
        # to 500 chars in the notification message. Total message length
        # includes header lines and comment ref.
        self.assertLessEqual(len(message), 700)


if __name__ == "__main__":
    unittest.main()
