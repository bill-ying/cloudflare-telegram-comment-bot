"""Membership policy.

Membership verification is expressed as a strategy: a policy decides
whether a Telegram user is an eligible channel member.  Two policies are
provided: one calls the Bot API directly, and a cached decorator wraps
any policy with a short TTL cache (instance state only; no module globals).
"""

from __future__ import annotations

import time
from abc import ABC, abstractmethod

from ..telegram.api import TelegramClient


class StatusEligibility(ABC):
    """Strategy deciding eligibility from a getChatMember result."""

    @abstractmethod
    def is_eligible(self, member: dict | None) -> bool: ...


class StandardStatusEligibility(StatusEligibility):
    """Standard eligibility: creator/administrator/member are eligible;
    restricted is eligible only if the member flag says they may
    participate."""

    def is_eligible(self, member: dict | None) -> bool:
        if not member:
            return False
        status = (member.get("status") or "").lower()
        if status in {"creator", "administrator", "member"}:
            return True
        if status == "restricted":
            return member.get("is_member") is True
        return False


class MembershipPolicy(ABC):
    """Strategy interface for membership checks."""

    @abstractmethod
    async def is_eligible(
        self, telegram: TelegramClient, channel_id: int, user_id: int
    ) -> bool: ...


class BotApiMembershipPolicy(MembershipPolicy):
    """Policy that queries the Telegram Bot API via getChatMember."""

    def __init__(self, eligibility: StatusEligibility | None = None) -> None:
        self._eligibility = eligibility or StandardStatusEligibility()

    async def is_eligible(
        self, telegram: TelegramClient, channel_id: int, user_id: int
    ) -> bool:
        member = await telegram.get_chat_member(chat_id=channel_id, user_id=user_id)
        return self._eligibility.is_eligible(member)


class CachedMembershipPolicy(MembershipPolicy):
    """Decorator that caches membership checks with a TTL.

    The cache is instance state only (per isolate).  It is used to reduce
    API calls without allowing stale access.
    """

    def __init__(self, policy: MembershipPolicy, ttl: int = 60) -> None:
        self._policy = policy
        self._ttl = ttl
        self._cache: dict[tuple[int, int], tuple[bool, float]] = {}

    async def is_eligible(
        self, telegram: TelegramClient, channel_id: int, user_id: int
    ) -> bool:
        key = (channel_id, user_id)
        cached = self._cache.get(key)
        if cached is not None and time.time() - cached[1] < self._ttl:
            return cached[0]
        result = await self._policy.is_eligible(telegram, channel_id, user_id)
        self._cache[key] = (result, time.time())
        return result
