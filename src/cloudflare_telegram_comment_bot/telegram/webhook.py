"""Dispatch private Telegram bot commands after webhook authentication."""

from __future__ import annotations

from typing import Any


async def process_update(update: dict, env: Any, fetch_fn: Any) -> None:
    message = update.get("message") or update.get("edited_message")
    if not isinstance(message, dict):
        return
    chat = message.get("chat") or {}
    sender = message.get("from") or {}
    text = message.get("text", "")
    user_id = sender.get("id")
    if chat.get("type") != "private" or user_id is None:
        return
    if not isinstance(text, str) or not text.startswith("/"):
        return
    command, _, rest = text.partition(" ")
    from ..admin.commands import handle_admin_command

    await handle_admin_command(
        command.split("@", 1)[0].lower(), rest.strip(), int(user_id), env, fetch_fn
    )
