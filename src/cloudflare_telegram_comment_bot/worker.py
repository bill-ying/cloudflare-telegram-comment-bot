"""Cloudflare Workers Python entry point for the Telegram Comment Bot.

Routes:
  OPTIONS /*            Empty response — 204 (same-origin API, no CORS grant).
  GET  /health          Health check.
  GET  /app             Mini App frontend (self-contained HTML).
  POST /webhook         Telegram Bot API webhook (secret-token protected).
  GET/POST /api/*       Mini App JSON API (initData authenticated).

Environment bindings (secrets via Cloudflare Worker Secrets; other settings via
environment bindings):

  TELEGRAM_BOT_TOKEN            (secret)
  TELEGRAM_WEBHOOK_SECRET       (secret)
  TELEGRAM_CHANNEL_ID
  ADMIN_TELEGRAM_USER_ID
  ADMIN_DISPLAY_NAME
  PUBLIC_IDENTITY_MODE
  MAX_COMMENT_LENGTH
  INIT_DATA_MAX_AGE_SECONDS
"""

from __future__ import annotations

import json
from typing import Any

try:
    from workers import Response, WorkerEntrypoint
except ImportError:  # local stdlib test environment
    Response = None
    WorkerEntrypoint = object


class _Response:
    """Minimal response object usable both by Workers runtime and ASGI adapters."""

    def __init__(
        self, body: str = "", status: int = 200, headers: dict | None = None
    ) -> None:
        self.body = body
        self.status = status
        self.headers = dict(headers or {})
        self.headers.setdefault("Content-Type", "application/json; charset=utf-8")

    def to_workers(self):
        if Response is None:
            return {"body": self.body, "status": self.status, "headers": self.headers}
        return Response(self.body, status=self.status, headers=self.headers)


def _json_response(
    payload: Any, status: int = 200, headers: dict | None = None
) -> _Response:
    return _Response(body=json.dumps(payload), status=status, headers=headers)


async def _await_value(value: Any) -> Any:
    return await value if hasattr(value, "__await__") else value


def _error(message: str, status: int = 400) -> _Response:
    return _json_response({"error": message}, status=status)


def _url_query(url: str) -> dict[str, str]:
    from urllib.parse import parse_qsl, urlparse

    return dict(parse_qsl(urlparse(url).query, keep_blank_values=True))


# ---------------------------------------------------------------------------
# Env helpers (Workers binding / os.environ fallback)
# ---------------------------------------------------------------------------


def env_str(env: Any, key: str, default: str | None = None) -> str | None:
    if env is not None:
        value = getattr(env, key, None)
        if value is not None:
            return str(value)
    import os

    return os.environ.get(key, default)


def env_int(env: Any, key: str, default: int) -> int:
    raw = env_str(env, key, None)
    if raw is None:
        return default
    try:
        return int(raw)
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------------------
# Telegram Bot API helper (outbound fetch via Workers global `fetch`)
# ---------------------------------------------------------------------------


async def _tg_api(
    fetch: Any,
    bot_token: str,
    method: str,
    params: dict | None = None,
) -> dict:
    """Call the Telegram Bot API and return parsed JSON response body."""
    url = f"https://api.telegram.org/bot{bot_token}/{method}"
    body = json.dumps(params or {})
    resp = await fetch(
        url,
        method="POST",
        headers={"Content-Type": "application/json"},
        body=body,
    )
    text = await resp.text()
    try:
        return json.loads(text) if text else {}
    except json.JSONDecodeError:
        return {}


async def _tg_get_chat_member(
    fetch: Any, bot_token: str, chat_id: int, user_id: int
) -> dict | None:
    data = await _tg_api(
        fetch, bot_token, "getChatMember", {"chat_id": chat_id, "user_id": user_id}
    )
    if not data.get("ok"):
        return None
    return data.get("result")


async def _tg_send_message(fetch: Any, bot_token: str, chat_id: int, text: str) -> dict:
    return await _tg_api(
        fetch,
        bot_token,
        "sendMessage",
        {"chat_id": chat_id, "text": text},
    )


def _is_eligible_status(status: str | None) -> bool:
    return (status or "").lower() in {"creator", "administrator", "member"}


def _is_eligible_member(member: dict | None) -> bool:
    if not member:
        return False
    status = (member.get("status") or "").lower()
    return status in {"creator", "administrator", "member"} or (
        status == "restricted" and member.get("is_member") is True
    )


# ---------------------------------------------------------------------------
# Request parsing helpers
# ---------------------------------------------------------------------------


def _request_path(url: str) -> str:
    from urllib.parse import urlparse

    return urlparse(url).path or "/"


def _header_value(request, name: str) -> str:
    headers = getattr(request, "headers", None)
    if headers is None:
        return ""
    if hasattr(headers, "get"):
        value = headers.get(name)
        if value:
            return str(value)
        lowered = name.lower()
        if lowered != name:
            value = headers.get(lowered)
            if value:
                return str(value)
    if hasattr(headers, "items"):
        lowered = name.lower()
        for key, value in headers.items():
            if str(key).lower() == lowered:
                return str(value) if value is not None else ""
    return ""


def _extract_init_data(request) -> str:
    """Read initData from ``Authorization: tma <initData>`` header (Telegram Mini App convention)."""
    authorization = _header_value(request, "Authorization")
    if isinstance(authorization, str):
        parts = authorization.split(" ", 1)
        if len(parts) == 2 and parts[0].lower() == "tma":
            return parts[1]
    return ""


def _extract_webhook_secret(request) -> str:
    return _header_value(request, "X-Telegram-Bot-Api-Secret-Token")


async def _read_json(request) -> dict | None:
    try:
        text = await request.text()
        return json.loads(text) if text else None
    except Exception:
        return None


def _constant_time_compare(a: str, b: str) -> bool:
    import hmac

    return hmac.compare_digest(a.encode(), b.encode())


# ---------------------------------------------------------------------------
# Main fetch handler
# ---------------------------------------------------------------------------


async def fetch(request, env, ctx) -> _Response:
    method = getattr(request, "method", "GET")
    url = getattr(request, "url", "")
    path = _request_path(url)
    global _global_fetch
    if _global_fetch is None:
        try:
            from workers import fetch as runtime_fetch

            _global_fetch = runtime_fetch
        except ImportError:
            pass

    # --- OPTIONS / CORS preflight ---
    if method == "OPTIONS":
        return _Response(status=204)

    # --- Health ---
    if path == "/health":
        return _json_response({"status": "ok"})

    # --- Mini App frontend ---
    if path == "/app":
        return _Response(
            body=_MINI_APP_HTML,
            status=200,
            headers={"Content-Type": "text/html; charset=utf-8"},
        )

    # --- Webhook ---
    if path == "/webhook" and method == "POST":
        return await _handle_webhook(request, env)

    # --- API routes ---
    if path.startswith("/api/"):
        origin = _header_value(request, "Origin")
        if method == "POST" and origin:
            from urllib.parse import urlparse

            parsed_url = urlparse(url)
            if origin != f"{parsed_url.scheme}://{parsed_url.netloc}":
                return _error("cross-origin request rejected", status=403)
        return await _handle_api(request, env, ctx)

    return _error("not found", status=404)


class Default(WorkerEntrypoint):
    """Cloudflare Python Workers entry point."""

    async def fetch(self, request):
        return (await fetch(request, self.env, self.ctx)).to_workers()


# ---------------------------------------------------------------------------
# Webhook handling
# ---------------------------------------------------------------------------


async def _handle_webhook(request, env) -> _Response:
    provided = _extract_webhook_secret(request)
    expected = env_str(env, "TELEGRAM_WEBHOOK_SECRET")
    if not expected or not _constant_time_compare(provided, expected):
        return _error("invalid webhook secret", status=401)

    try:
        update = await _read_json(request)
    except Exception:
        return _error("invalid update payload", status=400)
    if not isinstance(update, dict):
        return _error("invalid update payload", status=400)

    update_id = update.get("update_id")
    if not isinstance(update_id, int) or isinstance(update_id, bool):
        return _error("missing update_id", status=400)

    db = getattr(env, "DB", None)
    if db is None:
        return _error("D1 binding not configured", status=500)

    now = int(__import__("time").time())

    stmt = db.prepare("SELECT 1 FROM webhook_updates WHERE update_id = ?").bind(
        int(update_id)
    )
    existing = await _await_value(stmt.first())
    if existing:
        return _json_response({"status": "duplicate"})

    try:
        await _await_value(
            db.prepare(
                "INSERT INTO webhook_updates (update_id, processed_at) VALUES (?, ?)"
            )
            .bind(int(update_id), now)
            .run()
        )
    except Exception:
        # A concurrent delivery already inserted this update id.
        return _json_response({"status": "duplicate"})
    try:
        await _process_update(update, env)
    except Exception:
        # Let Telegram retry transient failures. Remove the claim first so the
        # retry is not mistaken for an already processed update.
        try:
            await _await_value(
                db.prepare("DELETE FROM webhook_updates WHERE update_id = ?")
                .bind(int(update_id))
                .run()
            )
        except Exception:
            # Returning an error still asks Telegram to retry. If cleanup failed,
            # the retry will be treated as a duplicate, so surface this failure.
            return _error("webhook processing failed", status=500)
        return _error("webhook processing failed", status=500)

    return _json_response({"status": "ok"})


async def _process_update(update: dict, env: Any) -> None:
    """Route an incoming Telegram update to the right handler (best effort)."""
    from .telegram.webhook import process_update

    await process_update(update, env, _global_fetch)


# ---------------------------------------------------------------------------
# API route handlers
# ---------------------------------------------------------------------------


async def _handle_api(request, env, ctx=None) -> _Response:
    url = getattr(request, "url", "")
    path = _request_path(url)
    method = getattr(request, "method", "GET")
    query = _url_query(url)
    init_data = _extract_init_data(request)

    bot_token = env_str(env, "TELEGRAM_BOT_TOKEN")
    if not bot_token:
        return _error("server misconfigured", status=500)

    max_age = env_int(env, "INIT_DATA_MAX_AGE_SECONDS", 300)
    max_comment_len = env_int(env, "MAX_COMMENT_LENGTH", 1000)

    # --- Validate initData ---
    from .auth.init_data import InitDataError, extract_user, validate_init_data

    try:
        params = validate_init_data(init_data, bot_token, max_age)
    except InitDataError as exc:
        return _error(str(exc), status=401)

    try:
        user = extract_user(params)
    except InitDataError:
        return _error("initData missing user info", status=401)

    # --- /api/discussion ---
    if path == "/api/discussion":
        if method == "GET":
            return await _api_discussion_get(query, user, bot_token, env)
        if method == "POST":
            body = await _read_json(request)
            if not isinstance(body, dict):
                return _error("invalid body", status=400)
            return await _api_discussion_post(
                body, query, user, bot_token, env, max_comment_len, ctx
            )

    # --- /api/moderate ---
    if path == "/api/moderate" and method == "POST":
        body = await _read_json(request)
        if not isinstance(body, dict):
            return _error("invalid body", status=400)
        return await _api_moderate(body, user, env)

    # --- /api/admin/lock ---
    if path == "/api/admin/lock" and method == "POST":
        body = await _read_json(request)
        if not isinstance(body, dict):
            return _error("invalid body", status=400)
        return await _api_admin_lock(body, user, env)

    return _error("not found", status=404)


# -- /api/discussion GET ----------------------------------------------------


async def _api_discussion_get(
    query: dict, user: dict, bot_token: str, env
) -> _Response:
    ref = query.get("ref", "")
    if not ref:
        return _error("post reference is required", status=400)

    channel_id_raw = env_str(env, "TELEGRAM_CHANNEL_ID")
    if not channel_id_raw:
        return _error("server misconfigured", status=500)
    try:
        channel_id = int(channel_id_raw)
    except ValueError:
        return _error("server misconfigured", status=500)

    user_id_raw = user.get("id")
    if user_id_raw is None:
        return _error("initData missing user id", status=401)
    try:
        user_id = int(user_id_raw)
    except ValueError:
        return _error("invalid user id", status=401)

    # --- Membership check (server-side via Telegram Bot API) ---
    try:
        member = await _tg_get_chat_member(
            fetch=_global_fetch,
            bot_token=bot_token,
            chat_id=channel_id,
            user_id=user_id,
        )
    except Exception:
        return _error("cannot verify membership", status=403)
    if not _is_eligible_member(member):
        return _error("access denied: not a channel member", status=403)

    db = getattr(env, "DB", None)
    if db is None:
        return _error("D1 binding not configured", status=500)

    from .comments.service import list_comments, resolve_post

    post = await resolve_post(db=db, channel_id=channel_id, ref=ref)
    if post is None:
        return _error("discussion not found", status=404)

    limit = min(int(query.get("limit", "50") or 50), 200)
    before_raw = query.get("before")
    before = None
    before_ref = None
    if before_raw and ":" in before_raw:
        before_part, _, before_ref = before_raw.partition(":")
        before = int(before_part) if before_part.isdigit() else None
    from .comments.service import upsert_user

    profile = await upsert_user(db, user_id, user.get("username"))
    comments = await list_comments(
        db=db, post_id=post["id"], limit=limit, before=before, before_ref=before_ref
    )
    name_row = await _await_value(
        db.prepare("SELECT value FROM config WHERE key = 'admin_display_name'").first()
    )
    admin_name = (
        name_row["value"]
        if name_row
        else env_str(env, "ADMIN_DISPLAY_NAME", "Channel Admin")
    )

    public = [_comment_public_view(c) for c in comments]

    return _json_response(
        {
            "post": {
                "ref": post["ref"],
                "title": post.get("title"),
                "locked": bool(post.get("locked")),
                "commentEnabled": bool(post.get("comment_enabled")),
            },
            "comments": public,
            "adminDisplayName": admin_name,
            "viewer": {
                "isAdmin": str(user_id) == env_str(env, "ADMIN_TELEGRAM_USER_ID"),
                "displayName": _viewer_display_name({**user, **profile}, env),
            },
            "hasMore": len(public) >= limit,
        }
    )


def _comment_public_view(comment: dict) -> dict:
    return {
        "ref": comment.get("public_ref"),
        "author": comment.get("display_name"),
        "text": "Comment removed by admin"
        if comment.get("status", 1) == 0
        else comment.get("text"),
        "isAdmin": bool(comment.get("is_admin", 0)),
        "createdAt": int(comment.get("created_at") or 0),
        "parentRef": comment.get("parent_ref"),
        "hidden": bool(comment.get("status", 1) == 0),
    }


def _viewer_display_name(user: dict, env) -> str:
    mode = env_str(env, "PUBLIC_IDENTITY_MODE", "username_or_pseudonym")
    username = user.get("username") if isinstance(user, dict) else None
    if mode == "pseudonym_only" or not username:
        return user.get("pseudonym", "Member") if isinstance(user, dict) else "Member"
    return f"@{username}"


# -- /api/discussion POST ---------------------------------------------------


async def _api_discussion_post(
    body: dict,
    query: dict,
    user: dict,
    bot_token: str,
    env,
    max_comment_len: int,
    ctx=None,
) -> _Response:
    ref = query.get("ref", "")
    if not ref:
        return _error("post reference is required", status=400)

    channel_id_raw = env_str(env, "TELEGRAM_CHANNEL_ID")
    if not channel_id_raw:
        return _error("server misconfigured", status=500)
    try:
        channel_id = int(channel_id_raw)
    except ValueError:
        return _error("server misconfigured", status=500)

    raw_text = body.get("text")
    if not isinstance(raw_text, str):
        return _error("comment text must be plain text", status=400)
    text = raw_text.strip()
    if not text:
        return _error("comment must not be empty", status=400)
    if len(text) > max_comment_len:
        return _error(f"comment too long (max {max_comment_len})", status=400)

    parent_ref = body.get("parent_ref")
    idempotency_key = body.get("idempotency_key")
    if parent_ref is not None and (
        not isinstance(parent_ref, str) or len(parent_ref) > 128
    ):
        return _error("invalid parent comment reference", status=400)
    if not isinstance(idempotency_key, str) or not (16 <= len(idempotency_key) <= 128):
        return _error("valid idempotency key required", status=400)

    db = getattr(env, "DB", None)
    if db is None:
        return _error("D1 binding not configured", status=500)

    # --- Membership check ---
    user_id_raw = user.get("id")
    if user_id_raw is None:
        return _error("initData missing user id", status=401)
    try:
        user_id = int(user_id_raw)
    except ValueError:
        return _error("invalid user id", status=401)

    try:
        member = await _tg_get_chat_member(
            fetch=_global_fetch,
            bot_token=bot_token,
            chat_id=channel_id,
            user_id=user_id,
        )
    except Exception:
        return _error("cannot verify membership", status=403)
    if not _is_eligible_member(member):
        return _error("access denied: not a channel member", status=403)

    from .comments.service import (
        check_rate_limit,
        create_comment,
        resolve_comment_by_ref,
        resolve_post,
        upsert_user,
    )

    post = await resolve_post(db=db, channel_id=channel_id, ref=ref)
    if post is None:
        return _error("discussion not found", status=404)
    if not bool(post.get("comment_enabled")):
        return _error("comments are disabled for this post", status=403)
    if bool(post.get("locked")):
        return _error("discussion is locked", status=403)

    parent_id = None
    if parent_ref:
        parent = await resolve_comment_by_ref(
            db=db, post_id=post["id"], public_ref=parent_ref
        )
        if parent is None:
            return _error("parent comment not found", status=400)
        if parent.get("post_id") != post["id"]:
            return _error("parent comment belongs to another post", status=400)
        if parent.get("parent_id") is not None:
            return _error("replies can only target a top-level comment", status=400)
        parent_id = parent.get("id")

    # --- Determine public display name ---
    is_admin = str(user_id) == env_str(env, "ADMIN_TELEGRAM_USER_ID")
    if is_admin:
        display_name = env_str(env, "ADMIN_DISPLAY_NAME", "Channel Admin")
    else:
        mode = env_str(env, "PUBLIC_IDENTITY_MODE", "username_or_pseudonym")
        username = user.get("username") if isinstance(user, dict) else None
        if mode == "pseudonym_only" or not username:
            display_name = (
                user.get("pseudonym", "Member") if isinstance(user, dict) else "Member"
            )
        else:
            display_name = f"@{username}"

    profile = await upsert_user(db, user_id, user.get("username"))
    if not await check_rate_limit(db, profile["id"]):
        return _error("rate limit reached; try again shortly", status=429)
    comment, created = await create_comment(
        db=db,
        post_id=post["id"],
        author_id=profile["id"],
        text=text,
        display_name=display_name,
        is_admin=is_admin,
        parent_id=parent_id,
        idempotency_key=idempotency_key,
    )

    if created:
        admin_id = env_str(env, "ADMIN_TELEGRAM_USER_ID")
        if admin_id and _global_fetch:

            async def notify_admin():
                try:
                    await _tg_send_message(
                        _global_fetch,
                        bot_token,
                        int(admin_id),
                        f"New {'reply' if parent_ref else 'comment'} on {ref} by {display_name}:\n{text[:500]}\nComment ref: {comment['public_ref']}",
                    )
                except Exception:
                    return

            try:
                if ctx is not None and hasattr(ctx, "waitUntil"):
                    ctx.waitUntil(notify_admin())
                else:
                    await notify_admin()
            except Exception:
                pass

    return _json_response(
        {"comment": _comment_public_view(comment)},
        status=201 if created else 200,
    )


# -- /api/moderate POST -----------------------------------------------------


async def _api_moderate(body: dict, user: dict, env) -> _Response:
    from .comments.service import moderate_comment

    comment_ref = body.get("comment_ref")
    action = body.get("action")
    if not comment_ref or not action:
        return _error("comment_ref and action required", status=400)

    # Admin check — numeric id only.
    if str(user.get("id")) != env_str(env, "ADMIN_TELEGRAM_USER_ID"):
        return _error("admin only", status=403)

    if action not in {"hide", "restore"}:
        return _error("unknown action", status=400)
    comment = await moderate_comment(
        db=getattr(env, "DB", None), public_ref=str(comment_ref), action=action
    )

    if comment is None:
        return _error("comment not found", status=404)
    return _json_response(_comment_public_view(comment))


# -- /api/admin/lock POST ---------------------------------------------------


async def _api_admin_lock(body: dict, user: dict, env) -> _Response:
    from .comments.service import set_post_locked

    post_ref = body.get("post_ref")
    locked = body.get("locked")
    if not isinstance(post_ref, str) or not isinstance(locked, bool):
        return _error("post_ref and locked required", status=400)

    if str(user.get("id")) != env_str(env, "ADMIN_TELEGRAM_USER_ID"):
        return _error("admin only", status=403)

    # Find post by its opaque ref.
    # We need channel_id to scope; read from binding.
    channel_id_raw = env_str(env, "TELEGRAM_CHANNEL_ID")
    channel_id = (
        int(channel_id_raw)
        if channel_id_raw and channel_id_raw.lstrip("-").isdigit()
        else None
    )

    from .comments.service import resolve_post as _resolve_post

    db = getattr(env, "DB", None)
    post = (
        await _resolve_post(db=db, channel_id=channel_id, ref=post_ref)
        if channel_id is not None
        else None
    )
    if post is None:
        return _error("post not found", status=404)

    await set_post_locked(db=db, post_id=post["id"], locked=bool(locked))
    return _json_response({"postRef": post["ref"], "locked": bool(locked)})


# ---------------------------------------------------------------------------
# Globals
# ---------------------------------------------------------------------------

# The Workers runtime exposes a global `fetch`.  When running outside Workers
# (e.g. unit tests / local dev ASGI adapter), callers can monkeypatch this
# module attribute.
_global_fetch: Any = None


# ---------------------------------------------------------------------------
# Mini App HTML (self-contained; keep in sync with web/index.html if provided)
# ---------------------------------------------------------------------------

_MINI_APP_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
<title>Comments</title>
<script src="https://telegram.org/js/telegram-web-app.js"></script>
<style>
  * { box-sizing: border-box; }
  body { margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif; background: #f7f7f7; color: #222; font-size: 14px; }
  header { background: #ffffff; border-bottom: 1px solid #e5e5ea; padding: 8px 12px; display: flex; align-items: center; gap: 8px; position: sticky; top: 0; z-index: 2; }
  header h1 { font-size: 16px; margin: 0; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; flex: 1; }
  .back { border: none; background: transparent; font-size: 20px; line-height: 1; padding: 0 4px; cursor: pointer; }
  main { padding: 8px; max-height: calc(100vh - 52px); overflow: auto; }
  .post-title { font-size: 13px; color: #6b6b77; margin: 0 0 6px 0; }
  .count { font-size: 12px; color: #6b6b77; margin-bottom: 8px; }
  .comment { background: #ffffff; border-radius: 10px; padding: 8px 10px; margin-bottom: 8px; border: 1px solid #e5e5ea; }
  .comment.hidden { border-color: #d9d9dc; background: #f2f2f5; opacity: 0.85; }
  .meta { display: flex; align-items: baseline; gap: 6px; margin-bottom: 5px; font-size: 12px; }
  .author { font-weight: 700; color: #0066cc; }
  .admin-badge { background: #e7f3ff; color: #0066cc; border: 1px solid #bcdfff; border-radius: 8px; padding: 1px 6px; font-size: 11px; font-weight: 700; margin-left: 6px; }
  .admin-name { color: #0066cc; font-weight: 700; }
  .tombstone { color: #8e8e93; font-style: italic; }
  .text { white-space: pre-wrap; word-break: break-word; margin-bottom: 6px; }
  .time { color: #6b6b77; }
  .replies { margin: 6px 0 0 14px; border-left: 2px solid #e5e5ea; padding-left: 8px; }
  .replies .comment { margin-left: 0; border-left: none; padding-left: 10px; }
  .row { display: flex; align-items: center; gap: 8px; margin-top: 8px; }
  textarea { flex: 1; min-height: 40px; border: 1px solid #c6c6ce; border-radius: 8px; padding: 8px; font: inherit; resize: none; }
  button.primary { background: #0066cc; color: #ffffff; border: none; border-radius: 8px; padding: 8px 14px; font-weight: 700; cursor: pointer; }
  button.primary:disabled { opacity: 0.5; cursor: not-allowed; }
  .error { color: #d93025; background: #fdecec; border: 1px solid #f2c7c7; border-radius: 8px; padding: 8px 10px; margin-bottom: 8px; display: none; }
  .empty { color: #6b6b77; text-align: center; padding: 16px 0; }
  .lock { text-align: center; color: #6b6b77; font-size: 13px; padding: 16px 0; }
  button.secondary { background: transparent; border: 1px solid #c6c6ce; border-radius: 8px; padding: 6px 10px; cursor: pointer; font-size: 12px; }
  button.secondary:disabled { opacity: 0.5; cursor: not-allowed; }
  .admin-actions { margin-top: 6px; text-align: right; }
  button.admin { background: #ffe9e9; color: #d93025; border: 1px solid #f2c7c7; border-radius: 8px; padding: 4px 10px; font-size: 12px; cursor: pointer; }
</style>
</head>
<body>
<header>
  <button class="back" id="btnBack">&#8592;</button>
  <h1 id="title">Comments</h1>
</header>
<main>
  <p class="post-title" id="postTitle"></p>
  <p class="count" id="commentCount">0 comments</p>
  <div class="error" id="errorBox"><div id="errorMsg"></div></div>
  <div id="commentsList"></div>
  <div class="empty" id="emptyState" style="display:none">No comments yet. Be the first!</div>
  <div class="lock" id="lockState" style="display:none">Discussion is locked.</div>
  <div class="lock" id="disabledState" style="display:none">Comments are disabled for this post.</div>
  <div class="row">
  <textarea id="input" aria-label="Write a comment" placeholder="Write a comment…" maxlength="1000"></textarea>
    <button class="primary" id="btnSend">Send</button>
  </div>
  <div id="countdown"></div>
  <button class="secondary" id="btnLoadMore" style="display:none">Load more</button>
</main>
<script>
(() => {
  const EL = id => document.getElementById(id);
  const twa = window.Telegram && window.Telegram.WebApp;
  const initData = twa ? twa.initData : "";
  const startParam = twa ? (twa.initDataUnsafe && twa.initDataUnsafe.start_param || "") : (new URLSearchParams(location.search).get("startapp") || "");
  const MAX_LEN = 1000;

  let postRef = "";
  let commentsLocked = false;
  let commentsEnabled = true;
  let viewerIsAdmin = false;
  let adminDisplayName = "Channel Admin";
  let viewerDisplayName = "Member";
  let cursor = null;
  let hasMore = false;
  let loading = false;
  let sending = false;
  let pendingIdempotencyKey = null;
  const commentsByRef = new Map();
  const childrenByParent = new Map();
  const topLevelRefs = [];

  function escText(node, text) { node.textContent = text; } // safe: never innerHTML with user content

  function api(path, method, body) {
    const headers = { "Content-Type": "application/json", "Authorization": "tma " + initData };
    return fetch(path, { method, headers, body: body ? JSON.stringify(body) : undefined })
      .then(async r => { const json = await r.json().catch(() => ({})); if (!r.ok) throw Object.assign(new Error(json.error || "request failed"), { status: r.status }); return json; });
  }

  function showError(msg) {
    const box = EL("errorBox"); const msgE = EL("errorMsg");
    msgE.textContent = msg || "";
    box.style.display = "block";
  }
  function hideError() { EL("errorBox").style.display = "none"; }

  function render() {
    const list = EL("commentsList");
    list.innerHTML = "";
    let anyVisible = false;
    for (const ref of topLevelRefs) {
      const c = commentsByRef.get(ref);
      if (!c) continue;
      anyVisible = true;
      list.appendChild(commentElement(c));
      const kids = (childrenByParent.get(ref) || []).slice().sort((a, b) => a.created_at - b.created_at);
      if (kids.length) {
        const wrap = document.createElement("div"); wrap.className = "replies";
        for (const k of kids) wrap.appendChild(commentElement(k, true));
        list.appendChild(wrap);
      }
    }
    EL("emptyState").style.display = anyVisible ? "none" : "block";
    EL("lockState").style.display = commentsLocked ? "block" : "none";
    EL("disabledState").style.display = !commentsLocked && !commentsEnabled ? "block" : "none";
    EL("input").disabled = commentsLocked || !commentsEnabled;
    EL("btnLoadMore").style.display = hasMore && !loading ? "block" : "none";
    EL("countdown").textContent = `${EL("input").value.length}/${MAX_LEN}`;
    const total = topLevelRefs.length + [...childrenByParent.values()].reduce((a,b)=>a+b.length,0);
    EL("commentCount").textContent = `${total} comment${total !== 1 && "" || "s"}`;
  }

  function commentElement(c, isReply = false) {
    const div = document.createElement("div");
    div.className = "comment" + (c.hidden ? " hidden" : "") + (isReply ? " reply" : "");
    const meta = document.createElement("div"); meta.className = "meta";
    const author = document.createElement("span"); author.className = "author";
    escText(author, c.author);
    meta.appendChild(author);
    if (c.isAdmin) {
      const badge = document.createElement("span"); badge.className = "admin-badge"; escText(badge, "Admin");
      const name = document.createElement("span"); name.className = "admin-name"; escText(name, adminDisplayName);
      meta.appendChild(badge); meta.appendChild(name);
    }
    const time = document.createElement("span"); time.className = "time";
    escText(time, c.timeStr);
    meta.appendChild(time);
    div.appendChild(meta);

    const text = document.createElement("div"); text.className = "text";
    if (c.hidden) { escText(text, "Comment removed by admin"); text.classList.add("tombstone"); }
    else { escText(text, c.text); }
    div.appendChild(text);

    if (!isReply && !c.hidden && !commentsLocked && commentsEnabled) {
      const rep = document.createElement("button"); rep.className = "secondary"; escText(rep, "Reply");
      rep.onclick = () => { EL("input").placeholder = "Replying to " + c.author + "…"; window.parentRefToReply = c.ref; EL("input").focus(); };
      div.appendChild(rep);
    }
    if (viewerIsAdmin && !c.hidden) {
      const act = document.createElement("button"); act.className = "admin"; escText(act, "Hide");
      act.onclick = () => moderate(c.ref, "hide");
      div.appendChild(act);
    }
    if (viewerIsAdmin && c.hidden) {
      const act = document.createElement("button"); act.className = "admin"; escText(act, "Restore");
      act.onclick = () => moderate(c.ref, "restore");
      div.appendChild(act);
    }
    return div;
  }

  async function load() {
    if (loading) return;
    loading = true;
    try {
      const url = new URL("/api/discussion", location.origin);
      url.searchParams.set("ref", postRef);
      if (cursor) url.searchParams.set("before", cursor);
      url.searchParams.set("limit", "50");
      const data = await api(url.pathname + url.search, "GET");
      if (data.post) {
        commentsLocked = !!data.post.locked;
        commentsEnabled = !!data.post.commentEnabled;
        viewerIsAdmin = !!(data.viewer && data.viewer.isAdmin);
        adminDisplayName = data.adminDisplayName || "Channel Admin";
        viewerDisplayName = data.viewer && data.viewer.displayName || viewerDisplayName;
        EL("title").textContent = data.post.title || "Comments";
        EL("postTitle").textContent = data.post.title || "";
      }
      for (const c of (data.comments || [])) addComment(c);
      hasMore = data.hasMore === true;
      cursor = data.comments && data.comments.length ? `${data.comments[data.comments.length - 1].createdAt}:${data.comments[data.comments.length - 1].ref}` : cursor;
      render();
    } catch (e) {
      if (e.status === 401) showError("Not authorized. Start the bot and join the channel, then reopen this Mini App.");
      else if (e.status === 403) showError("Access denied: you must be a member of the channel.");
      else showError(e.message || "Failed to load comments.");
    } finally {
      loading = false;
    }
  }

  function addComment(c) {
    const timeStr = c.createdAt ? new Date(c.createdAt * 1000).toLocaleString() : "";
    const entry = {
      ref: c.ref, author: c.author, text: c.text || "", hidden: !!c.hidden,
      is_admin: !!c.isAdmin, created_at: c.createdAt, timeStr,
      parent_ref: c.parentRef || null,
    };
    commentsByRef.set(entry.ref, entry);
    if (entry.parent_ref) {
      (childrenByParent.get(entry.parent_ref) || []).push(entry);
      childrenByParent.set(entry.parent_ref, childrenByParent.get(entry.parent_ref));
    } else {
      topLevelRefs.push(entry.ref);
      topLevelRefs.sort((a, b) => commentsByRef.get(a).created_at - commentsByRef.get(b).created_at);
    }
  }

  async function send() {
    const input = EL("input");
    const text = input.value.trim();
    if (!text || loading || sending || commentsLocked || !commentsEnabled) return;
    const parentRef = window.parentRefToReply || null;
    pendingIdempotencyKey = pendingIdempotencyKey || crypto.randomUUID();
    sending = true;
    EL("btnSend").disabled = true;
    try {
      const data = await api("/api/discussion?ref=" + encodeURIComponent(postRef), "POST", {
        text, parent_ref: parentRef, idempotency_key: pendingIdempotencyKey,
      });
      addComment(data.comment || data);
      input.value = "";
      pendingIdempotencyKey = null;
      window.parentRefToReply = null;
      EL("input").placeholder = "Write a comment…";
      render();
    } catch (e) {
      showError(e.status === 403 ? (e.message || "Cannot post here.") : (e.message || "Failed to send comment."));
    } finally {
      sending = false;
      EL("btnSend").disabled = false;
    }
  }

  async function moderate(ref, action) {
    if (!viewerIsAdmin) return;
    try {
      await api("/api/moderate", "POST", { comment_ref: ref, action });
      const c = commentsByRef.get(ref);
      if (c) c.hidden = action === "hide";
      render();
    } catch (e) { showError(e.message || "Moderation failed."); }
  }

  EL("btnSend").onclick = send;
  EL("input").addEventListener("input", () => { EL("countdown").textContent = `${EL("input").value.length}/${MAX_LEN}`; hideError(); });
  EL("input").addEventListener("keydown", e => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } });
  EL("btnLoadMore").onclick = load;
  EL("btnBack").onclick = () => { twa ? twa.close() : history.back(); };

  postRef = startParam;
  if (!postRef) showError("No discussion reference. Open this Mini App from a post's Comment button.");
  else load();

  // Telegram Web App readiness.
  if (twa) { try { twa.expand(); twa.ready(); } catch (_) {} }
})();
</script>
</body>
</html>
"""
