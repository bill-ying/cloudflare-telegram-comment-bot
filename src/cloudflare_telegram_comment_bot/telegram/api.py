"""Telegram Bot API client (Adapter).

Wraps the outbound ``fetch`` call into a single class.  Production code
depends on :class:`TelegramClient`, not on free-floating async functions.
"""

from __future__ import annotations

import json
from typing import Any


class TelegramAPIError(RuntimeError):
    """Telegram returned an unsuccessful API result."""


class TelegramClient:
    """Minimal Telegram Bot API client.

    Uses the Workers ``fetch`` global (or a monkeypatched stand-in in tests)
    to make outbound API calls.  All methods are asynchronous.
    """

    def __init__(self, fetch_fn: Any, bot_token: str) -> None:
        if not callable(fetch_fn):
            raise ValueError("fetch_fn must be callable")
        self._fetch = fetch_fn
        self._token = bot_token

    async def request(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        headers: dict[str, Any] | None = None,
    ) -> dict:
        """Make a Telegram Bot API request and return the result dict."""
        payload: dict[str, Any] = dict(params or {})
        payload.update(json_body or {})
        url = f"https://api.telegram.org/bot{self._token}/{method}"
        body = json.dumps(payload)
        resp = await self._fetch(
            url,
            method="POST",
            headers={"Content-Type": "application/json", **(headers or {})},
            body=body,
        )
        raw = await resp.text()
        try:
            data = json.loads(raw) if raw else {}
        except (TypeError, json.JSONDecodeError) as exc:
            raise TelegramAPIError("Telegram returned invalid JSON") from exc
        if not data.get("ok"):
            raise TelegramAPIError(f"Telegram API error {data.get('error_code')}")
        return data.get("result", {})

    async def send_message(
        self,
        chat_id: int | str,
        text: str,
        parse_mode: str | None = None,
    ) -> dict:
        payload: dict[str, Any] = {"chat_id": chat_id, "text": text}
        if parse_mode:
            payload["parse_mode"] = parse_mode
        return await self.request("sendMessage", json_body=payload)

    async def get_chat_member(
        self,
        chat_id: int | str,
        user_id: int | str,
    ) -> dict:
        return await self.request(
            "getChatMember",
            params={"chat_id": chat_id, "user_id": user_id},
        )
