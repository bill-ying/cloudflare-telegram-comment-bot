"""Async Telegram Bot API client based on Workers fetch."""

from __future__ import annotations

import json
from typing import Any


class TelegramAPIError(RuntimeError):
    """Telegram returned an unsuccessful API result."""


async def request(
    fetch_fn: Any,
    bot_token: str,
    method: str,
    params: dict[str, Any] | None = None,
    json_body: dict[str, Any] | None = None,
    headers: dict[str, Any] | None = None,
) -> dict:
    if not callable(fetch_fn):
        raise TelegramAPIError("outbound fetch is unavailable")
    payload = dict(params or {})
    payload.update(json_body or {})
    response = fetch_fn(
        f"https://api.telegram.org/bot{bot_token}/{method}",
        method="POST",
        headers={"Content-Type": "application/json", **(headers or {})},
        body=json.dumps(payload).encode("utf-8"),
    )
    if hasattr(response, "__await__"):
        response = await response
    raw = response.text()
    if hasattr(raw, "__await__"):
        raw = await raw
    try:
        data = json.loads(raw) if raw else {}
    except (TypeError, json.JSONDecodeError) as exc:
        raise TelegramAPIError("Telegram returned invalid JSON") from exc
    if not data.get("ok"):
        raise TelegramAPIError(f"Telegram API error {data.get('error_code')}")
    return data.get("result", {})


async def get_chat_member(
    fetch_fn: Any, bot_token: str, chat_id: int | str, user_id: int | str
) -> dict:
    return await request(
        fetch_fn,
        bot_token,
        "getChatMember",
        params={"chat_id": chat_id, "user_id": user_id},
    )


async def send_message(
    fetch_fn: Any,
    bot_token: str,
    chat_id: int | str,
    text: str,
    parse_mode: str | None = None,
) -> dict:
    payload: dict[str, Any] = {"chat_id": chat_id, "text": text}
    if parse_mode:
        payload["parse_mode"] = parse_mode
    return await request(fetch_fn, bot_token, "sendMessage", json_body=payload)
