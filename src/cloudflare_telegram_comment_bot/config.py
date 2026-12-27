"""Configuration binding helpers.

Provides a single source of truth for environment/secret bindings
through the :class:`Config` class.  Production code depends on this
class instead of calling ``getattr(env, key)`` ad hoc.
"""

from __future__ import annotations

import os
from typing import Any


class Config:
    """Typed access to environment bindings and secrets.

    Wraps a Worker ``env`` binding object (whose attributes are the
    environment variables and secrets), falling back to ``os.environ``
    for local development.  All values are read-only properties.
    """

    DEFAULTS: dict[str, str | int] = {
        "ADMIN_DISPLAY_NAME": "Channel Admin",
        "PUBLIC_IDENTITY_MODE": "username_or_pseudonym",
        "MAX_COMMENT_LENGTH": "1000",
        "INIT_DATA_MAX_AGE_SECONDS": "300",
        "MINI_APP_SHORT_NAME": "comments",
    }

    # Telegram chat member statuses eligible for discussion access
    # (spec section 2.3): creator, administrator, member, restricted.
    ELIGIBLE_STATUSES = {"creator", "administrator", "member", "restricted"}

    def __init__(self, env: Any = None) -> None:
        self._env = env

    def _read(self, key: str) -> str | None:
        env = self._env
        if env is not None:
            value = getattr(env, key, None)
            if value is not None:
                return str(value)
        return os.environ.get(key)

    def __getitem__(self, key: str) -> str:
        value = self._read(key)
        if value is None:
            if key in self.DEFAULTS:
                return str(self.DEFAULTS[key])
            raise KeyError(key)
        return value

    def get(self, key: str, default: str | None = None) -> str | None:
        return self._read(key) if self._read(key) is not None else default

    def int(self, key: str, default: int) -> int:
        raw = self.get(key)
        if raw is None:
            return default
        try:
            return int(raw)
        except (TypeError, ValueError):
            return default

    def bool(self, key: str, default: bool = False) -> bool:
        raw = self.get(key)
        if raw is None:
            return default
        return raw.strip().lower() in {"1", "true", "yes", "on"}

    # ---- Secrets ----

    @property
    def bot_token(self) -> str | None:
        return self.get("TELEGRAM_BOT_TOKEN")

    @property
    def webhook_secret(self) -> str | None:
        return self.get("TELEGRAM_WEBHOOK_SECRET")

    # ---- Non-secret bindings ----

    @property
    def channel_id(self) -> int | None:
        raw = self.get("TELEGRAM_CHANNEL_ID")
        if not raw or not raw.lstrip("-").isdigit():
            return None
        return int(raw)

    @property
    def admin_user_id(self) -> int | None:
        raw = self.get("ADMIN_TELEGRAM_USER_ID")
        if not raw or not raw.lstrip("-").isdigit():
            return None
        return int(raw)

    @property
    def admin_display_name(self) -> str:
        return self.get(
            "ADMIN_DISPLAY_NAME", self.DEFAULTS["ADMIN_DISPLAY_NAME"]
        ) or str(self.DEFAULTS["ADMIN_DISPLAY_NAME"])

    @property
    def public_identity_mode(self) -> str:
        return self.get("PUBLIC_IDENTITY_MODE", self.DEFAULTS["PUBLIC_IDENTITY_MODE"])

    @property
    def max_comment_length(self) -> int:
        return self.int("MAX_COMMENT_LENGTH", int(self.DEFAULTS["MAX_COMMENT_LENGTH"]))

    @property
    def init_data_max_age_seconds(self) -> int:
        return self.int(
            "INIT_DATA_MAX_AGE_SECONDS", int(self.DEFAULTS["INIT_DATA_MAX_AGE_SECONDS"])
        )

    @property
    def bot_username(self) -> str | None:
        return self.get("BOT_USERNAME")

    @property
    def mini_app_short_name(self) -> str | None:
        return self.get("MINI_APP_SHORT_NAME", self.DEFAULTS["MINI_APP_SHORT_NAME"])


# Backwards-compatible module-level helpers used during the migration.
# Prefer :class:`Config`; these delegates keep old call sites working.
def env_str(env: Any, key: str, default: str | None = None) -> str | None:
    if env is not None:
        value = getattr(env, key, None)
        if value is not None:
            return str(value)
    return os.environ.get(key, default)


def env_int(env: Any, key: str, default: int) -> int:
    raw = env_str(env, key, None)
    if raw is None:
        return default
    try:
        return int(raw)
    except (TypeError, ValueError):
        return default


def env_bool(env: Any, key: str, default: bool = False) -> bool:
    raw = env_str(env, key, None)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def admin_display_name(env: Any = None) -> str:
    return Config(env).admin_display_name
