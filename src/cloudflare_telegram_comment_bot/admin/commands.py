"""Private Telegram admin commands. Every action is gated by numeric user ID."""

from __future__ import annotations

import secrets
from typing import Any
from urllib.parse import quote

from ..config import env_str


async def _await(value: Any) -> Any:
    return await value if hasattr(value, "__await__") else value


async def _send(
    fetch_fn: Any, token: str, chat_id: int, text: str, markup: dict | None = None
) -> None:
    from ..telegram.api import request

    body = {"chat_id": chat_id, "text": text}
    if markup:
        body["reply_markup"] = markup
    await request(fetch_fn, token, "sendMessage", json_body=body)


async def handle_admin_command(
    cmd: str, rest: str, user_id: int, env: Any, fetch_fn: Any
) -> None:
    admin_id = env_str(env, "ADMIN_TELEGRAM_USER_ID")
    token = env_str(env, "TELEGRAM_BOT_TOKEN")
    if not token:
        return
    if str(user_id) != str(admin_id):
        if cmd in {"/start", "/help"}:
            await _send(
                fetch_fn,
                token,
                user_id,
                "Open the Comments button on a channel post to join its discussion.",
            )
        return
    db = getattr(env, "DB", None)
    if cmd == "/start" or cmd == "/help":
        await _send(
            fetch_fn,
            token,
            user_id,
            "Admin commands: /attach <message_id>, /comments, /reply <comment_ref> <text>, /hide <comment_ref>, /restore <comment_ref>, /lock <post_ref>, /unlock <post_ref>, /disable <post_ref>, /enable <post_ref>, /setadminname <name>, /stats",
        )
        return
    if cmd == "/attach":
        await _attach(rest, user_id, env, fetch_fn)
        return
    if cmd in {"/lock", "/unlock"}:
        from ..comments.service import resolve_post, set_post_locked

        channel_id = env_str(env, "TELEGRAM_CHANNEL_ID")
        post = (
            await resolve_post(db, int(channel_id), rest)
            if channel_id and rest
            else None
        )
        if post:
            await set_post_locked(db, post["id"], cmd == "/lock")
            reply = f"Discussion {('locked' if cmd == '/lock' else 'unlocked')} for {post['ref']}."
        else:
            reply = "Post not found. Usage: /lock <post_ref>"
        await _send(fetch_fn, token, user_id, reply)
        return
    if cmd in {"/disable", "/enable"}:
        from ..comments.service import resolve_post, set_comments_enabled

        channel_id = env_str(env, "TELEGRAM_CHANNEL_ID")
        post = (
            await resolve_post(db, int(channel_id), rest)
            if channel_id and rest
            else None
        )
        if post:
            await set_comments_enabled(db, post["id"], cmd == "/enable")
            reply = f"Comments {'enabled' if cmd == '/enable' else 'disabled'} for {post['ref']}."
        else:
            reply = f"Post not found. Usage: {cmd} <post_ref>"
        await _send(fetch_fn, token, user_id, reply)
        return
    if cmd == "/setadminname":
        name = rest.strip()[:80]
        if not name:
            await _send(fetch_fn, token, user_id, "Usage: /setadminname <name>")
        else:
            await _await(
                db.prepare(
                    "INSERT INTO config (key, value) VALUES ('admin_display_name', ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value"
                )
                .bind(name)
                .run()
            )
            await _send(fetch_fn, token, user_id, "Public administrator name updated.")
        return
    if cmd in {"/hide", "/restore"}:
        from ..comments.service import moderate_comment

        result = await moderate_comment(
            db, rest.strip(), "hide" if cmd == "/hide" else "restore"
        )
        await _send(
            fetch_fn,
            token,
            user_id,
            "Comment updated." if result else "Comment not found.",
        )
        return
    if cmd == "/reply":
        from ..comments.service import (
            create_comment,
            resolve_comment_by_ref,
            upsert_user,
        )

        ref, _, text = rest.partition(" ")
        channel_id = env_str(env, "TELEGRAM_CHANNEL_ID")
        target = None
        if channel_id and ref and text.strip():
            # Resolve public comment reference to its post without trusting message text for IDs.
            target = await _await(
                db.prepare(
                    "SELECT c.post_id FROM comments c JOIN posts p ON p.id = c.post_id "
                    "WHERE c.public_ref = ? AND p.channel_id = ?"
                )
                .bind(ref, int(channel_id))
                .first()
            )
        if target:
            post_id = target["post_id"]
            parent = await resolve_comment_by_ref(db, post_id, ref)
            if parent is None or parent.get("parent_id") is not None:
                await _send(
                    fetch_fn, token, user_id, "Replies must target a top-level comment."
                )
                return
            admin = await upsert_user(db, user_id, None)
            name = await _admin_name(db, env)
            await create_comment(
                db,
                post_id,
                admin["id"],
                text.strip(),
                name,
                True,
                parent["id"],
                secrets.token_urlsafe(16),
            )
            await _send(fetch_fn, token, user_id, "Administrator reply posted.")
        else:
            await _send(fetch_fn, token, user_id, "Usage: /reply <comment_ref> <text>")
        return
    if cmd == "/comments":
        from ..comments.service import _extract_rows

        result = await _await(
            db.prepare(
                "SELECT c.public_ref, c.display_name, c.text, u.telegram_id FROM comments c JOIN users u ON u.id = c.author_id WHERE c.status = 1 ORDER BY c.created_at DESC LIMIT 10"
            ).all()
        )
        rows = _extract_rows(result)
        lines = [
            f"{r['public_ref']} · {r['display_name']} (private Telegram ID {r['telegram_id']}): {str(r['text'])[:120]}"
            for r in rows
        ]
        await _send(
            fetch_fn,
            token,
            user_id,
            "Recent comments:\n" + ("\n".join(lines) if lines else "None"),
        )
        return
    if cmd == "/stats":
        row = await _await(db.prepare("SELECT COUNT(*) AS n FROM comments").first())
        await _send(fetch_fn, token, user_id, f"Comments: {row['n'] if row else 0}")
        return
    await _send(fetch_fn, token, user_id, "Unknown command. Send /help.")


async def _admin_name(db: Any, env: Any) -> str:
    row = await _await(
        db.prepare("SELECT value FROM config WHERE key = 'admin_display_name'").first()
    )
    return (
        str(row["value"])
        if row
        else (env_str(env, "ADMIN_DISPLAY_NAME", "Channel Admin") or "Channel Admin")
    )


async def _attach(message_id_raw: str, admin_id: int, env: Any, fetch_fn: Any) -> None:
    from ..telegram.api import request

    token = env_str(env, "TELEGRAM_BOT_TOKEN")
    channel = env_str(env, "TELEGRAM_CHANNEL_ID")
    bot_username = env_str(env, "BOT_USERNAME")
    app_name = env_str(env, "MINI_APP_SHORT_NAME")
    if not (
        token and channel and bot_username and app_name and message_id_raw.isdigit()
    ):
        if token:
            await _send(
                fetch_fn,
                token,
                admin_id,
                "Configure BOT_USERNAME and MINI_APP_SHORT_NAME, then use /attach <message_id>.",
            )
        return
    message_id = int(message_id_raw)
    db = getattr(env, "DB", None)
    found = await _await(
        db.prepare("SELECT ref FROM posts WHERE channel_id = ? AND message_id = ?")
        .bind(int(channel), message_id)
        .first()
    )
    ref = str(found["ref"]) if found else secrets.token_urlsafe(18)
    title = "Channel post"
    if not found:
        post_id = "p_" + secrets.token_urlsafe(18)
        now = int(__import__("time").time())
        await _await(
            db.prepare(
                "INSERT INTO posts (id, ref, channel_id, message_id, title, comment_enabled, locked, created_at, updated_at) VALUES (?, ?, ?, ?, ?, 1, 0, ?, ?)"
            )
            .bind(post_id, ref, int(channel), message_id, title, now, now)
            .run()
        )
    url = f"https://t.me/{quote(bot_username)}/{quote(app_name)}?startapp={quote(ref)}"
    try:
        await request(
            fetch_fn,
            token,
            "editMessageReplyMarkup",
            json_body={
                "chat_id": int(channel),
                "message_id": message_id,
                "reply_markup": {
                    "inline_keyboard": [
                        [
                            {
                                "text": "💬 参与讨论 - Click here, then tap Launch.",
                                "url": url,
                            }
                        ]
                    ]
                },
            },
        )
    except Exception:
        await _send(
            fetch_fn,
            token,
            admin_id,
            "Telegram could not edit that message. The discussion reference is registered; check the channel ID and bot edit rights, then retry /attach.",
        )
        return
    await _send(
        fetch_fn, token, admin_id, f"Comment button attached for discussion {ref}."
    )
