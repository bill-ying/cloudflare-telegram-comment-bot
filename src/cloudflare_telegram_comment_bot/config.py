"""Configuration keys and defaults for the comment bot."""

from __future__ import annotations

import os

# --- Secrets (Cloudflare Worker Secrets / .dev.vars) -----------------------

TELEGRAM_BOT_TOKEN = "TELEGRAM_BOT_TOKEN"
TELEGRAM_WEBHOOK_SECRET = "TELEGRAM_WEBHOOK_SECRET"

# --- Non-secret configuration (environment bindings) -----------------------

TELEGRAM_CHANNEL_ID = "TELEGRAM_CHANNEL_ID"
ADMIN_TELEGRAM_USER_ID = "ADMIN_TELEGRAM_USER_ID"
ADMIN_DISPLAY_NAME = "ADMIN_DISPLAY_NAME"
PUBLIC_IDENTITY_MODE = "PUBLIC_IDENTITY_MODE"
MAX_COMMENT_LENGTH = "MAX_COMMENT_LENGTH"
INIT_DATA_MAX_AGE_SECONDS = "INIT_DATA_MAX_AGE_SECONDS"

# --- Defaults --------------------------------------------------------------

DEFAULT_ADMIN_DISPLAY_NAME = "Channel Admin"
DEFAULT_PUBLIC_IDENTITY_MODE = "username_or_pseudonym"  # or "pseudonym_only"
DEFAULT_MAX_COMMENT_LENGTH = 1000
DEFAULT_INIT_DATA_MAX_AGE_SECONDS = 300  # 5 minutes

# Telegram chat member statuses (spec section 2.3)
ELIGIBLE_STATUSES = {"creator", "administrator", "member", "restricted"}


def env_str(env: object | None, key: str, default: str | None = None) -> str | None:
    """Read a string binding from env (Workers) or os.environ (local/dev)."""
    if env is not None:
        value = getattr(env, key, None)
        if value is not None:
            return str(value)
    return os.environ.get(key, default)


def env_int(env: object | None, key: str, default: int) -> int:
    raw = env_str(env, key, None)
    if raw is None:
        return default
    try:
        return int(raw)
    except (TypeError, ValueError):
        return default


def env_bool(env: object | None, key: str, default: bool = False) -> bool:
    raw = env_str(env, key, None)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def admin_display_name(env: object | None = None) -> str:
    return (
        env_str(env, ADMIN_DISPLAY_NAME, DEFAULT_ADMIN_DISPLAY_NAME)
        or DEFAULT_ADMIN_DISPLAY_NAME
    )
