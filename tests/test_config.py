"""Unit tests for Config class."""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from cloudflare_telegram_comment_bot.config import Config


class TestConfig(unittest.TestCase):
    def setUp(self):
        self.env = SimpleNamespace(
            TELEGRAM_BOT_TOKEN="test-token",
            TELEGRAM_CHANNEL_ID="-1001234567890",
            ADMIN_TELEGRAM_USER_ID="99",
            ADMIN_DISPLAY_NAME="Channel Admin",
            PUBLIC_IDENTITY_MODE="pseudonym_only",
            MAX_COMMENT_LENGTH="200",
            INIT_DATA_MAX_AGE_SECONDS="600",
        )

    def test_reads_bindings_from_env(self):
        config = Config(self.env)
        self.assertEqual(config.bot_token, "test-token")
        self.assertEqual(config.channel_id, -1001234567890)
        self.assertEqual(config.admin_user_id, 99)
        self.assertEqual(config.admin_display_name, "Channel Admin")
        self.assertEqual(config.public_identity_mode, "pseudonym_only")
        self.assertEqual(config.max_comment_length, 200)
        self.assertEqual(config.init_data_max_age_seconds, 600)

    def test_falls_back_to_defaults(self):
        config = Config({})
        self.assertEqual(config.admin_display_name, "Channel Admin")
        self.assertEqual(config.public_identity_mode, "username_or_pseudonym")
        self.assertEqual(config.max_comment_length, 1000)
        self.assertEqual(config.init_data_max_age_seconds, 300)

    def test_get_with_default(self):
        config = Config({})
        self.assertIsNone(config.get("MISSING_KEY"))
        self.assertEqual(config.get("MISSING_KEY", "fallback"), "fallback")

    def test_int_coercion(self):
        env = SimpleNamespace(FOO="42")
        self.assertEqual(Config(env).int("FOO", 0), 42)

    def test_int_invalid_uses_default(self):
        env = SimpleNamespace(FOO="not-a-number")
        self.assertEqual(Config(env).int("FOO", 7), 7)

    def test_bool_true_values(self):
        for val in ("1", "true", "TRUE", "Yes", "on"):
            env = SimpleNamespace(B=val)
            self.assertTrue(Config(env).bool("B", False))

    def test_bool_false_values(self):
        for val in ("0", "false", "no", "off", ""):
            env = SimpleNamespace(B=val)
            self.assertFalse(Config(env).bool("B", True))

    def test_bot_token_and_webhook_secret_none_when_missing(self):
        config = Config({})
        self.assertIsNone(config.bot_token)
        self.assertIsNone(config.webhook_secret)

    def test_channel_id_none_when_non_numeric(self):
        env = SimpleNamespace(TELEGRAM_CHANNEL_ID="not-a-number")
        self.assertIsNone(Config(env).channel_id)


if __name__ == "__main__":
    unittest.main()
