"""Telegram Mini App initData validation (HMAC-SHA-256).

Implements Telegram's documented Web App initData validation algorithm exactly:

1. Parse the initData query string.
2. Remove the ``hash`` parameter.
3. Sort the remaining ``key=value`` pairs lexicographically by key.
4. Join them with ``\n`` to form the data check string.
5. Derive the secret key as HMAC-SHA-256 with ``WebAppData`` as the key and
   the bot token as the message.
6. Compute HMAC-SHA-256 over the data check string using that secret key.
7. Compare the result with the provided hash in constant time.
8. Validate ``auth_date`` against a configurable maximum age.

Never log raw initData, the bot token, or the authentication hash.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from urllib.parse import parse_qsl


class InitDataError(ValueError):
    """Raised when initData is missing, malformed, expired or invalid."""


def _derive_secret_key(bot_token: str) -> bytes:
    """Derive the Telegram Mini App initData key from the bot token."""
    return hmac.new(b"WebAppData", bot_token.encode("utf-8"), hashlib.sha256).digest()


def parse_init_data(raw: str) -> dict[str, str]:
    """Parse an initData query string into a dict of decoded values."""
    if not raw or not isinstance(raw, str):
        raise InitDataError("missing initData")
    if len(raw) > 8192:
        raise InitDataError("initData is too large")
    if "=" not in raw:
        # No key=value pairs at all — clearly malformed.
        raise InitDataError("malformed initData")
    pairs = parse_qsl(raw, keep_blank_values=True)
    if not pairs:
        raise InitDataError("malformed initData")
    if len({key for key, _ in pairs}) != len(pairs):
        raise InitDataError("initData contains duplicate fields")
    return {key: value for key, value in pairs}


def validate_init_data(
    init_data: str, bot_token: str, max_age_seconds: int
) -> dict[str, str]:
    """Validate initData and return the remaining parameters (hash removed).

    Raises :class:`InitDataError` on any validation failure.
    """
    params = parse_init_data(init_data)

    provided_hash = params.pop("hash", None)
    if not provided_hash:
        raise InitDataError("initData is missing hash")

    data_check_string = "\n".join(
        f"{key}={value}" for key, value in sorted(params.items())
    )
    secret_key = _derive_secret_key(bot_token)
    computed = hmac.new(
        secret_key, data_check_string.encode("utf-8"), hashlib.sha256
    ).hexdigest()

    if not hmac.compare_digest(computed, provided_hash):
        raise InitDataError("initData hash is invalid")

    auth_date_raw = params.get("auth_date", "")
    if not auth_date_raw or not auth_date_raw.lstrip("-").isdigit():
        raise InitDataError("initData is missing auth_date")

    age = int(time.time()) - int(auth_date_raw)
    if max_age_seconds <= 0 or age < 0 or age > max_age_seconds:
        raise InitDataError("initData has expired")

    return params


def extract_user(params: dict[str, str]) -> dict:
    """Extract and decode the ``user`` object from validated initData params."""
    user_raw = params.get("user", "{}")
    try:
        user = json.loads(user_raw) if isinstance(user_raw, str) else user_raw
    except json.JSONDecodeError:
        raise InitDataError("initData user field is malformed")
    if not isinstance(user, dict) or "id" not in user:
        raise InitDataError("initData user field is missing id")
    return user
