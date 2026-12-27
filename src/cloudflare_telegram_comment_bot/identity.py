"""Public display identity strategies."""

from __future__ import annotations

from abc import ABC, abstractmethod


class IdentityStrategy(ABC):
    """Strategy for formatting a user's public display name."""

    @abstractmethod
    def format(
        self,
        user: dict,
        *,
        is_admin: bool = False,
        admin_display_name: str = "Channel Admin",
    ) -> str: ...


class UsernameOrPseudonym(IdentityStrategy):
    """Show ``@username`` when available; otherwise a stable pseudonym."""

    def format(
        self,
        user: dict,
        *,
        is_admin: bool = False,
        admin_display_name: str = "Channel Admin",
    ) -> str:
        username = user.get("username")
        if username:
            return f"@{username}"
        pseudonym = user.get("pseudonym", "Member")
        return pseudonym if pseudonym else "Member"


class PseudonymOnly(IdentityStrategy):
    """Always show a stable pseudonym; never a username."""

    def format(
        self,
        user: dict,
        *,
        is_admin: bool = False,
        admin_display_name: str = "Channel Admin",
    ) -> str:
        pseudonym = user.get("pseudonym", "Member")
        return pseudonym if pseudonym else "Member"


class AdminName(IdentityStrategy):
    """Show the configured administrator display name for admin users."""

    def format(
        self,
        user: dict,
        *,
        is_admin: bool = True,
        admin_display_name: str = "Channel Admin",
    ) -> str:
        if is_admin:
            return admin_display_name
        return ""
