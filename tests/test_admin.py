"""Private bot command authorization and association tests."""

from __future__ import annotations

import asyncio
import json
import unittest
from types import SimpleNamespace

from cloudflare_telegram_comment_bot.admin.commands import handle_admin_command
from tests.fakes.d1 import SqliteD1


class TelegramResponse:
    async def text(self):
        return json.dumps({"ok": True, "result": {"message_id": 1}})


class TestAdminCommands(unittest.TestCase):
    def setUp(self):
        self.db = SqliteD1()
        self.post_id = self.db.seed_post(ref="adminpost1")
        self.calls = []
        self.env = SimpleNamespace(
            DB=self.db,
            TELEGRAM_BOT_TOKEN="test-token",
            TELEGRAM_CHANNEL_ID="-1001234567890",
            ADMIN_TELEGRAM_USER_ID="99",
            ADMIN_DISPLAY_NAME="Channel Admin",
            BOT_USERNAME="example_bot",
            MINI_APP_SHORT_NAME="comments",
        )

        async def fake_fetch(url, **kwargs):
            self.calls.append((url, kwargs))
            return TelegramResponse()

        self.fetch = fake_fetch

    def test_non_admin_cannot_lock_a_post(self):
        asyncio.run(
            handle_admin_command("/lock", "adminpost1", 42, self.env, self.fetch)
        )
        post = (
            self.db.prepare("SELECT locked FROM posts WHERE id = ?")
            .bind(self.post_id)
            .first()
        )
        self.assertEqual(post["locked"], 0)
        self.assertEqual(self.calls, [])

    def test_admin_attach_associates_configured_channel_message(self):
        asyncio.run(handle_admin_command("/attach", "55", 99, self.env, self.fetch))
        post = (
            self.db.prepare(
                "SELECT channel_id, message_id, ref FROM posts WHERE channel_id = ? AND message_id = ?"
            )
            .bind(-1001234567890, 55)
            .first()
        )
        self.assertIsNotNone(post)
        self.assertEqual(
            len(self.calls), 2
        )  # edit channel markup and private acknowledgement
        body = json.loads(self.calls[0][1]["body"])
        button = body["reply_markup"]["inline_keyboard"][0][0]
        self.assertIn(f"startapp={post['ref']}", button["url"])

    def test_admin_comments_reads_d1_result_rows(self):
        author = self.db.seed_user(telegram_id=12345, username="alice")
        self.db.seed_comment(
            self.post_id, author, "Hello admin", "@alice", "commentref1"
        )
        asyncio.run(handle_admin_command("/comments", "", 99, self.env, self.fetch))
        self.assertEqual(len(self.calls), 1)
        body = json.loads(self.calls[0][1]["body"])
        self.assertIn("commentref1", body["text"])
        self.assertIn("@alice", body["text"])
        self.assertIn("12345", body["text"])
        self.assertIn("Hello admin", body["text"])


if __name__ == "__main__":
    unittest.main()
