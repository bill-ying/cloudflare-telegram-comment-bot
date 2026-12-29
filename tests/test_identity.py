"""Unit tests for identity strategies."""

from __future__ import annotations

import unittest

from cloudflare_telegram_comment_bot.identity import (
    AdminName,
    PseudonymOnly,
    UsernameOrPseudonym,
)


class TestUsernameOrPseudonym(unittest.TestCase):
    def test_username_displayed_when_present(self):
        strategy = UsernameOrPseudonym()
        user = {"username": "alice"}
        self.assertEqual(strategy.format(user), "@alice")

    def test_pseudonym_fallback_when_no_username(self):
        strategy = UsernameOrPseudonym()
        user = {"pseudonym": "Member xYz"}
        self.assertEqual(strategy.format(user), "Member xYz")

    def test_default_member_when_no_username_or_pseudonym(self):
        strategy = UsernameOrPseudonym()
        self.assertEqual(strategy.format({}), "Member")


class TestPseudonymOnly(unittest.TestCase):
    def test_never_shows_username(self):
        strategy = PseudonymOnly()
        user = {"username": "alice", "pseudonym": "Member abc"}
        self.assertEqual(strategy.format(user), "Member abc")

    def test_username_ignored(self):
        strategy = PseudonymOnly()
        user = {"username": "alice"}
        self.assertEqual(strategy.format(user), "Member")


class TestAdminName(unittest.TestCase):
    def test_admin_shows_configured_name(self):
        strategy = AdminName()
        self.assertEqual(
            strategy.format({}, is_admin=True, admin_display_name="Channel Admin"),
            "Channel Admin",
        )

    def test_non_admin_returns_empty(self):
        strategy = AdminName()
        self.assertEqual(strategy.format({}, is_admin=False), "")


if __name__ == "__main__":
    unittest.main()
