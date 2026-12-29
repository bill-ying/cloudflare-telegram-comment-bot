"""Unit tests for membership policy strategies."""

from __future__ import annotations

import unittest

from cloudflare_telegram_comment_bot.membership.policy import (
    CachedMembershipPolicy,
    StandardStatusEligibility,
)


class TestStandardStatusEligibility(unittest.TestCase):
    def setUp(self):
        self.strategy = StandardStatusEligibility()

    def test_creator_eligible(self):
        self.assertTrue(self.strategy.is_eligible({"status": "creator"}))

    def test_administrator_eligible(self):
        self.assertTrue(self.strategy.is_eligible({"status": "administrator"}))

    def test_member_eligible(self):
        self.assertTrue(self.strategy.is_eligible({"status": "member"}))

    def test_left_not_eligible(self):
        self.assertFalse(self.strategy.is_eligible({"status": "left"}))

    def test_kicked_not_eligible(self):
        self.assertFalse(self.strategy.is_eligible({"status": "kicked"}))

    def test_restricted_without_is_member_not_eligible(self):
        self.assertFalse(self.strategy.is_eligible({"status": "restricted"}))

    def test_restricted_with_is_member_eligible(self):
        self.assertTrue(
            self.strategy.is_eligible({"status": "restricted", "is_member": True})
        )

    def test_none_member_not_eligible(self):
        self.assertFalse(self.strategy.is_eligible(None))


class _FakePolicy:
    """A stub policy that returns a fixed value (for cache tests)."""

    def __init__(self, result: bool) -> None:
        self._result = result
        self.calls = 0

    async def is_eligible(self, telegram, channel_id, user_id) -> bool:
        self.calls += 1
        return self._result


class TestCachedMembershipPolicy(unittest.TestCase):
    def test_result_cached_within_ttl(self):
        policy = _FakePolicy(True)
        cached = CachedMembershipPolicy(policy, ttl=60)

        import asyncio

        async def run():
            return await cached.is_eligible(None, 1, 1)

        # Call twice; policy should be called only once.
        first = asyncio.run(run())
        second = asyncio.run(run())
        self.assertTrue(first)
        self.assertTrue(second)
        self.assertEqual(policy.calls, 1)

    def test_expired_cache_reresults(self):
        policy = _FakePolicy(True)
        cached = CachedMembershipPolicy(policy, ttl=0)
        import asyncio

        async def run():
            return await cached.is_eligible(None, 1, 1)

        asyncio.run(run())
        # ttl=0 means expired immediately; next call should call policy again
        asyncio.run(run())
        self.assertEqual(policy.calls, 2)


if __name__ == "__main__":
    unittest.main()
