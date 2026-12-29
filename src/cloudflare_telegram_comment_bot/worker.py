"""Cloudflare Workers fetch handler.

The module keeps thin HTTP plumbing (request parsing, responses) and
delegates all domain work to classes: App (composition root),
route handler classes (Command pattern for API routes), the admin
command registry, and the notification event bus.
"""

from __future__ import annotations

import json
import time
from abc import ABC, abstractmethod
from typing import Any

try:
    from workers import Response, WorkerEntrypoint
except ImportError:  # local stdlib test environment
    Response = None
    WorkerEntrypoint = object


# ---------------------------------------------------------------------------
# Response helpers
# ---------------------------------------------------------------------------


class _Response:
    """Minimal response object usable both by Workers runtime and tests."""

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


def _error(message: str, status: int = 400) -> _Response:
    return _json_response({"error": message}, status=status)


# ---------------------------------------------------------------------------
# Request parsing helpers
# ---------------------------------------------------------------------------


def _request_path(url: str) -> str:
    from urllib.parse import urlparse

    return urlparse(url).path or "/"


def _url_query(url: str) -> dict[str, str]:
    from urllib.parse import parse_qsl, urlparse

    return dict(parse_qsl(urlparse(url).query, keep_blank_values=True))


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


def _runtime_fetch():
    try:
        from workers import fetch as runtime_fetch

        return runtime_fetch
    except ImportError:
        return None


# ---------------------------------------------------------------------------
# App (composition root)
# ---------------------------------------------------------------------------

# Import domain modules here (after stdlib imports) for clarity.
from .admin.commands import AdminContext, build_registry  # noqa: E402
from .auth.init_data import InitDataError, extract_user, validate_init_data  # noqa: E402
from .comments.repository import CommentRepository  # noqa: E402
from .comments.service import CommentService, comment_public_view  # noqa: E402
from .config import Config  # noqa: E402
from .db.adapter import D1Database  # noqa: E402
from .membership.policy import BotApiMembershipPolicy  # noqa: E402
from .notifications.events import AdminCommentNotifier, CommentCreated, CommentEventBus  # noqa: E402
from .telegram.api import TelegramClient  # noqa: E402


class App:
    """Composition root: assembles all collaborators from env."""

    def __init__(self, env: Any, ctx: Any = None, fetch_fn: Any = None) -> None:
        self.env = env
        self.ctx = ctx
        self.config = Config(env)
        self.fetch_fn = fetch_fn if fetch_fn is not None else _runtime_fetch()
        raw_db = getattr(env, "DB", None)
        self.db = D1Database(raw_db) if raw_db is not None else None
        self.repo = CommentRepository(self.db) if self.db is not None else None
        self.service = CommentService(self.repo) if self.repo is not None else None

        token = self.config.bot_token
        if token is not None and self.fetch_fn is not None:
            self.telegram = TelegramClient(self.fetch_fn, token)
            # WorkerEntrypoint instances are invocation-scoped, so an
            # in-memory TTL decorator would be discarded after this request.
            self.membership = BotApiMembershipPolicy()
        else:
            self.telegram = None
            self.membership = None

        # Notification event bus (Observer) for new comments.
        admin_id = self.config.admin_user_id
        if self.telegram is not None and admin_id is not None:
            self.event_bus = CommentEventBus(
                AdminCommentNotifier(self.telegram, int(admin_id))
            )
        else:
            self.event_bus = None

        self.admin_registry = build_registry()

    # ------------------------------------------------------------------
    # Admin command dispatch
    # ------------------------------------------------------------------

    def admin_context(self, user_id: int, args: str) -> AdminContext:
        return AdminContext(
            self.config,
            self.repo,
            self.service,
            self.telegram,
            int(user_id),
            args,
        )

    async def dispatch_admin_command(
        self, command: str, rest: str, user_id: int
    ) -> None:
        ctx = self.admin_context(user_id, rest)
        await self.admin_registry.dispatch(command, ctx)

    # ------------------------------------------------------------------
    # Webhook processing
    # ------------------------------------------------------------------

    async def process_update(self, update: dict) -> None:
        channel_post = update.get("channel_post") or update.get("edited_channel_post")
        if isinstance(channel_post, dict):
            chat = channel_post.get("chat") or {}
            message_id = channel_post.get("message_id")
            text = channel_post.get("text") or channel_post.get("caption") or ""
            if chat.get("id") == self.config.channel_id and isinstance(message_id, int):
                first_line = next(
                    (line.strip() for line in text.splitlines() if line.strip()),
                    "Channel post",
                )
                await self.repo.upsert_channel_post(
                    int(chat["id"]), message_id, first_line[:200], int(time.time())
                )
            return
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
        await self.dispatch_admin_command(
            command.split("@", 1)[0].lower(), rest.strip(), int(user_id)
        )

    # ------------------------------------------------------------------
    # Webhook handler
    # ------------------------------------------------------------------

    async def handle_webhook(self, request) -> _Response:
        provided = _extract_webhook_secret(request)
        expected = self.config.webhook_secret
        if not expected or not _constant_time_compare(provided, expected):
            return _error("invalid webhook secret", status=401)
        update = await _read_json(request)
        if not isinstance(update, dict):
            return _error("invalid update payload", status=400)
        update_id = update.get("update_id")
        if not isinstance(update_id, int) or isinstance(update_id, bool):
            return _error("missing update_id", status=400)
        if self.repo is None:
            return _error("D1 binding not configured", status=500)
        if not await self.repo.claim_webhook_update(update_id):
            return _json_response({"status": "duplicate"})
        try:
            await self.process_update(update)
        except Exception:
            # Let Telegram retry transient failures: release the claim.
            try:
                await self.repo.release_webhook_update(update_id)
            except Exception:
                pass
            return _error("webhook processing failed", status=500)
        return _json_response({"status": "ok"})

    # ------------------------------------------------------------------
    # Main fetch dispatcher
    # ------------------------------------------------------------------

    async def fetch(self, request) -> _Response:
        method = getattr(request, "method", "GET")
        url = getattr(request, "url", "")
        path = _request_path(url)

        if method == "OPTIONS":
            return _Response(status=204)

        if path == "/health":
            return _json_response({"status": "ok"})

        if path == "/app":
            return await self._serve_app(request)

        if path == "/webhook" and method == "POST":
            return await self.handle_webhook(request)

        if path.startswith("/api/"):
            origin = _header_value(request, "Origin")
            if method == "POST" and origin:
                from urllib.parse import urlparse

                parsed = urlparse(url)
                if origin != f"{parsed.scheme}://{parsed.netloc}":
                    return _error("cross-origin request rejected", status=403)
            return await self._handle_api(request, url)

        return _error("not found", status=404)

    async def _serve_app(self, request) -> _Response:
        """Serve the Mini App from the assets binding (frontend/dist/comments-mini-app/browser/).

        In production, Wrangler routes /app directly to static assets via
        ``run_worker_first``; this fallback is used when requests reach the Worker.
        """
        assets = getattr(self.env, "ASSETS", None)
        if assets is None:
            return _error("Mini App assets not configured", status=503)
        resp = await assets.fetch(request)
        text = await resp.text()
        content_type = resp.headers.get("content-type") or "text/html; charset=utf-8"
        return _Response(
            body=text,
            status=getattr(resp, "status", 200),
            headers={"Content-Type": content_type},
        )

    async def _handle_api(self, request, url: str) -> _Response:
        query = _url_query(url)
        init_data = _extract_init_data(request)
        bot_token = self.config.bot_token
        if not bot_token:
            return _error("server misconfigured", status=500)
        try:
            params = validate_init_data(
                init_data, bot_token, self.config.init_data_max_age_seconds
            )
        except InitDataError as exc:
            return _error(str(exc), status=401)
        try:
            user = extract_user(params)
        except InitDataError:
            return _error("initData missing user info", status=401)

        method = getattr(request, "method", "GET")
        path = _request_path(url)

        # Route registry (Command pattern).
        route_cls = _route_for(method, path)
        if route_cls is None:
            return _error("not found", status=404)
        handler = route_cls()
        body = None
        if method == "POST":
            body = await _read_json(request)
            if not isinstance(body, dict):
                return _error("invalid body", status=400)
        rc = _RouteContext(self, request, query, user, body)
        return await handler.handle(rc)


# ---------------------------------------------------------------------------
# API route handler registry
# ---------------------------------------------------------------------------


class _RouteContext:
    """Parameter Object handed to route handlers."""

    def __init__(
        self, app: App, request: Any, query: dict, user: dict, body: dict | None
    ) -> None:
        self.app = app
        self.request = request
        self.query = query
        self.user = user
        self.body = body


class ApiRoute(ABC):
    method: str
    path: str

    @abstractmethod
    async def handle(self, rc: _RouteContext) -> _Response: ...


class DiscussionGetRoute(ApiRoute):
    method = "GET"
    path = "/api/discussion"

    async def handle(self, rc: _RouteContext) -> _Response:
        return await self._handle_get(rc)

    async def _handle_get(self, rc: _RouteContext) -> _Response:
        app = rc.app
        query = rc.query
        ref = query.get("ref", "")
        if not ref:
            return _error("post reference is required", status=400)
        channel_id = app.config.channel_id
        if channel_id is None:
            return _error("server misconfigured", status=500)
        user = rc.user
        user_id_raw = user.get("id")
        if user_id_raw is None:
            return _error("initData missing user id", status=401)
        try:
            user_id = int(user_id_raw)
        except (TypeError, ValueError):
            return _error("invalid user id", status=401)
        try:
            member = await app.membership.is_eligible(app.telegram, channel_id, user_id)
        except Exception:
            return _error("cannot verify membership", status=403)
        if not member:
            return _error("access denied: not a channel member", status=403)

        post = await app.service.resolve_post(channel_id, ref)
        if post is None:
            return _error("discussion not found", status=404)
        try:
            limit = int(query.get("limit", "50") or "50")
        except ValueError:
            return _error("limit must be an integer", status=400)
        if limit < 1:
            return _error("limit must be greater than zero", status=400)
        limit = min(limit, 200)
        before_raw = query.get("before")
        before = None
        before_ref = None
        if before_raw and ":" in before_raw:
            before_part, _, before_ref = before_raw.partition(":")
            before = int(before_part) if before_part.isdigit() else None
        profile = await app.service.upsert_user(user_id, user.get("username"))
        comments = await app.service.list_comments(
            post["id"], limit, before, before_ref
        )
        admin_row = await app.repo.get_config("admin_display_name")
        admin_display_name = (
            str(admin_row["value"]) if admin_row else app.config.admin_display_name
        )
        public = [comment_public_view(c) for c in comments]
        is_admin = str(user_id) == str(app.config.admin_user_id)
        viewer = {
            "isAdmin": is_admin,
            "displayName": app.service.display_name_for(
                {**user, **profile}, is_admin, app.config
            ),
        }
        return _json_response(
            {
                "post": {
                    "ref": post["ref"],
                    "title": post.get("title"),
                    "locked": bool(post.get("locked")),
                    "commentEnabled": bool(post.get("comment_enabled")),
                },
                "comments": public,
                "adminDisplayName": admin_display_name,
                "viewer": viewer,
                "hasMore": len(public) >= limit,
            }
        )


class DiscussionPostRoute(ApiRoute):
    method = "POST"
    path = "/api/discussion"

    async def handle(self, rc: _RouteContext) -> _Response:
        return await self._handle_post(rc)

    async def _handle_post(self, rc: _RouteContext) -> _Response:
        app = rc.app
        query = rc.query
        body = rc.body
        ref = query.get("ref", "")
        if not ref:
            return _error("post reference is required", status=400)
        channel_id = app.config.channel_id
        if channel_id is None:
            return _error("server misconfigured", status=500)
        raw_text = body.get("text") if body else None
        if not isinstance(raw_text, str):
            return _error("comment text must be plain text", status=400)
        text = raw_text.strip()
        if not text:
            return _error("comment must not be empty", status=400)
        max_len = app.config.max_comment_length
        if len(text) > max_len:
            return _error(f"comment too long (max {max_len})", status=400)
        parent_ref = body.get("parent_ref")
        idempotency_key = body.get("idempotency_key")
        if parent_ref is not None and (
            not isinstance(parent_ref, str) or len(parent_ref) > 128
        ):
            return _error("invalid parent comment reference", status=400)
        if not isinstance(idempotency_key, str) or not (
            16 <= len(idempotency_key) <= 128
        ):
            return _error("valid idempotency key required", status=400)

        user = rc.user
        user_id_raw = user.get("id")
        if user_id_raw is None:
            return _error("initData missing user id", status=401)
        try:
            user_id = int(user_id_raw)
        except (TypeError, ValueError):
            return _error("invalid user id", status=401)
        try:
            member = await app.membership.is_eligible(app.telegram, channel_id, user_id)
        except Exception:
            return _error("cannot verify membership", status=403)
        if not member:
            return _error("access denied: not a channel member", status=403)

        post = await app.service.resolve_post(channel_id, ref)
        if post is None:
            return _error("discussion not found", status=404)
        if not bool(post.get("comment_enabled")):
            return _error("comments are disabled for this post", status=403)
        if bool(post.get("locked")):
            return _error("discussion is locked", status=403)

        parent_id = None
        if parent_ref:
            parent = await app.repo.resolve_comment_by_ref(post["id"], parent_ref)
            if parent is None:
                return _error("parent comment not found", status=400)
            if parent.get("post_id") != post["id"]:
                return _error("parent comment belongs to another post", status=400)
            if parent.get("parent_id") is not None:
                return _error("replies can only target a top-level comment", status=400)
            parent_id = parent.get("id")

        profile = await app.service.upsert_user(user_id, user.get("username"))
        if not await app.repo.check_rate_limit(profile["id"]):
            return _error("rate limit reached; try again shortly", status=429)

        is_admin = str(user_id) == str(app.config.admin_user_id)
        display_name = app.service.display_name_for(
            {**user, **profile}, is_admin, app.config
        )

        comment, created = await app.service.create_comment(
            post_id=post["id"],
            author_id=profile["id"],
            text=text,
            display_name=display_name,
            is_admin=is_admin,
            parent_id=parent_id,
            idempotency_key=idempotency_key,
        )
        if created:
            event = CommentCreated(
                comment,
                post_ref=ref,
                display_name=display_name,
                is_reply=parent_ref is not None,
            )
            if app.event_bus is not None:
                app.event_bus.publish(event, app.ctx)

        return _json_response(
            {"comment": comment_public_view(comment)},
            status=201 if created else 200,
        )


class ModerateRoute(ApiRoute):
    method = "POST"
    path = "/api/moderate"

    async def handle(self, rc: _RouteContext) -> _Response:
        body = rc.body
        comment_ref = body.get("comment_ref") if body else None
        action = body.get("action") if body else None
        if not comment_ref or not action:
            return _error("comment_ref and action required", status=400)
        app = rc.app
        user = rc.user
        if str(user.get("id")) != str(app.config.admin_user_id):
            return _error("admin only", status=403)
        if action not in {"hide", "restore"}:
            return _error("unknown action", status=400)
        result = await app.service.moderate(str(comment_ref), action)
        if result is None:
            return _error("comment not found", status=404)
        return _json_response(comment_public_view(result))


class AdminLockRoute(ApiRoute):
    method = "POST"
    path = "/api/admin/lock"

    async def handle(self, rc: _RouteContext) -> _Response:
        body = rc.body
        post_ref = body.get("post_ref") if body else None
        locked = body.get("locked") if body else None
        if not isinstance(post_ref, str) or not isinstance(locked, bool):
            return _error("post_ref and locked required", status=400)
        app = rc.app
        user = rc.user
        if str(user.get("id")) != str(app.config.admin_user_id):
            return _error("admin only", status=403)
        channel_id = app.config.channel_id
        if channel_id is None:
            return _error("server misconfigured", status=500)
        post = await app.repo.resolve_post(channel_id, post_ref)
        if post is None:
            return _error("post not found", status=404)
        await app.service.set_post_locked(post["id"], locked)
        return _json_response({"postRef": post["ref"], "locked": bool(locked)})


_API_ROUTES = (
    DiscussionGetRoute,
    DiscussionPostRoute,
    ModerateRoute,
    AdminLockRoute,
)


def _route_for(method: str, path: str):
    for route in _API_ROUTES:
        if route.method == method and route.path == path:
            return route
    return None


# ---------------------------------------------------------------------------
# Default entrypoint (Workers runtime)
# ---------------------------------------------------------------------------


class Default(WorkerEntrypoint):
    """Cloudflare Python Workers entry point."""

    async def fetch(self, request):
        app = App(self.env, self.ctx)
        response = await app.fetch(request)
        return response.to_workers()


async def fetch(request, env, ctx=None, fetch_fn=None):
    """Module-level fetch used by tests and local stdlib runs."""
    app = App(env, ctx, fetch_fn=fetch_fn)
    return await app.fetch(request)
