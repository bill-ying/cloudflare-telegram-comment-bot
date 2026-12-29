"""Unit tests for the admin command registry (Command pattern)."""

from __future__ import annotations

import asyncio
import unittest
from types import SimpleNamespace

from cloudflare_telegram_comment_bot.admin.commands import (
    AdminContext,
    build_registry,
)
from cloudflare_telegram_comment_bot.comments.repository import CommentRepository
from cloudflare_telegram_comment_bot.comments.service import CommentService
from cloudflare_telegram_comment_bot.db.adapter import D1Database
from cloudflare_telegram_comment_bot.worker import App
from tests.fakes.d1 import SqliteD1


class _FakeTelegramClient:
    def __init__(self) -> None:
        self.sent = []

    async def send_message(self, chat_id, text, parse_mode=None) -> None:
        self.sent.append((chat_id, text))


def _make_ctx(db, user_id=99, args=""):
    config = SimpleNamespace(
        bot_token="test-token",
        channel_id=-1001234567890,
        admin_user_id=99,
        admin_display_name="Channel Admin",
    )
    repo = CommentRepository(D1Database(db))
    service = CommentService(repo)
    telegram = _FakeTelegramClient()
    return AdminContext(config, repo, service, telegram, user_id, args)


class TestAdminCommandRegistry(unittest.TestCase):
    def setUp(self):
        self.db = SqliteD1()
        self.db.seed_post(ref="adminpost1")

    def test_dispatch_routes_command(self):
        async def run():
            ctx = _make_ctx(self.db, user_id=99)
            registry = build_registry()
            await registry.dispatch("/stats", ctx)
            return ctx

        ctx = asyncio.run(run())
        self.assertEqual(len(ctx.telegram.sent), 1)
        self.assertEqual(ctx.telegram.sent[0], (99, "Comments: 0"))

    def test_dispatch_unknown_command(self):
        async def run():
            ctx = _make_ctx(self.db, user_id=99)
            registry = build_registry()
            await registry.dispatch("/nope", ctx)
            return ctx

        ctx = asyncio.run(run())
        self.assertEqual(len(ctx.telegram.sent), 1)
        self.assertIn("Unknown command", ctx.telegram.sent[0][1])

    def test_build_registry_has_all_commands(self):
        registry = build_registry()
        expected = {
            "/start",
            "/help",
            "/attach",
            "/lock",
            "/unlock",
            "/enable",
            "/disable",
            "/setadminname",
            "/hide",
            "/restore",
            "/reply",
            "/comments",
            "/stats",
        }
        actual = set(registry._commands.keys())
        self.assertEqual(actual, expected)

    def test_non_admin_dispatch_does_not_lock_post(self):
        env = SimpleNamespace(
            DB=self.db,
            TELEGRAM_BOT_TOKEN="test-token",
            TELEGRAM_CHANNEL_ID="-1001234567890",
            ADMIN_TELEGRAM_USER_ID="99",
        )

        async def fake_fetch(url, **kwargs):
            raise AssertionError("non-admin command should not call Telegram")

        app = App(env, fetch_fn=fake_fetch)
        asyncio.run(app.dispatch_admin_command("/lock", "adminpost1", 42))
        row = (
            self.db.prepare("SELECT locked FROM posts WHERE ref = ?")
            .bind("adminpost1")
            .first()
        )
        self.assertEqual(row["locked"], 0)


if __name__ == "__main__":
    unittest.main()
