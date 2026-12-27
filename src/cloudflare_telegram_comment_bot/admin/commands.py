"""Private Telegram admin commands (Command pattern).

Each command is an :class:`AdminCommand` object with a ``name`` and an
async ``handle(context)``.  :class:`AdminCommandRegistry` maps command
names to instances — no if/elif dispatch chains.
"""

from __future__ import annotations

import time
from abc import ABC, abstractmethod

from ..comments.factory import EntityFactory
from ..comments.repository import CommentRepository
from ..comments.service import CommentService
from ..config import Config
from ..db.adapter import D1Database
from ..telegram.api import TelegramClient

START_MESSAGE = "Open the Comments button on a channel post to join its discussion."
HELP_TEXT = (
    "Admin commands: /attach <message_id>, /comments, /reply <comment_ref> <text>, "
    "/hide <comment_ref>, /restore <comment_ref>, /lock <post_ref>, /unlock <post_ref>, "
    "/disable <post_ref>, /enable <post_ref>, /setadminname <name>, /stats"
)


class AdminContext:
    """Per-request context handed to command handlers (Parameter Object)."""

    def __init__(
        self,
        config: Config,
        repo: CommentRepository,
        service: CommentService,
        telegram: TelegramClient,
        user_id: int,
        args: str = "",
    ) -> None:
        self.config = config
        self.repo = repo
        self.service = service
        self.telegram = telegram
        self.user_id = user_id
        self.args = args

    @property
    def is_admin(self) -> bool:
        return str(self.user_id) == str(self.config.admin_user_id)

    async def send(self, text: str) -> None:
        await self.telegram.send_message(chat_id=self.user_id, text=text)

    async def admin_display_name(self) -> str:
        """Configured admin name: DB override first, then env binding."""
        row = await self.repo.get_config("admin_display_name")
        if row:
            return str(row["value"])
        return self.config.admin_display_name


class AdminCommand(ABC):
    """Base class for admin command handlers."""

    name: str

    @abstractmethod
    async def handle(self, ctx: AdminContext) -> None: ...


class _InfoCommand(AdminCommand):
    """/start and /help share behaviour: help text for admins,
    a pointer to the Comment button for everyone else."""

    async def handle(self, ctx: AdminContext) -> None:
        if ctx.is_admin:
            await ctx.send(HELP_TEXT)
        else:
            await ctx.send(START_MESSAGE)


class StartCommand(_InfoCommand):
    name = "/start"


class HelpCommand(_InfoCommand):
    name = "/help"


class AttachCommand(AdminCommand):
    name = "/attach"

    async def handle(self, ctx: AdminContext) -> None:
        if not ctx.is_admin:
            return
        message_id_raw = ctx.args.strip()
        token = ctx.config.bot_token
        channel_id = ctx.config.channel_id
        bot_username = ctx.config.bot_username
        app_name = ctx.config.mini_app_short_name
        if not (
            token
            and channel_id
            and bot_username
            and app_name
            and message_id_raw.isdigit()
        ):
            if token:
                await ctx.send(
                    "Configure BOT_USERNAME and MINI_APP_SHORT_NAME, then use /attach <message_id>."
                )
            return
        message_id = int(message_id_raw)
        existing = await ctx.repo.find_post_by_message_id(channel_id, message_id)
        if existing is not None:
            ref = str(existing["ref"])
        else:
            ref = EntityFactory.new_post_ref()
            post_id = EntityFactory.new_post_id()
            now = int(time.time())
            await ctx.repo.insert_post(
                post_id, ref, channel_id, message_id, "Channel post", now
            )
        url = f"https://t.me/{bot_username}/{app_name}?startapp={ref}"
        try:
            await ctx.telegram.request(
                "editMessageReplyMarkup",
                json_body={
                    "chat_id": channel_id,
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
            await ctx.send(
                "Telegram could not edit that message. The discussion reference is "
                "registered; check the channel ID and bot edit rights, then retry /attach."
            )
            return
        await ctx.send(f"Comment button attached for discussion {ref}.")


class _PostStateCommand(AdminCommand):
    """Base for lock/unlock and disable/enable commands."""

    action: str

    async def handle(self, ctx: AdminContext) -> None:
        if not ctx.is_admin:
            return
        channel_id = ctx.config.channel_id
        ref = ctx.args.strip()
        post = (
            await ctx.repo.resolve_post(channel_id, ref)
            if channel_id is not None and ref
            else None
        )
        if post is None:
            await ctx.send(f"Post not found. Usage: {self.name} <post_ref>")
            return
        if self.action == "lock":
            await ctx.service.set_post_locked(post["id"], True)
            reply = f"Discussion locked for {post['ref']}."
        elif self.action == "unlock":
            await ctx.service.set_post_locked(post["id"], False)
            reply = f"Discussion unlocked for {post['ref']}."
        elif self.action == "enable":
            await ctx.service.set_comments_enabled(post["id"], True)
            reply = f"Comments enabled for {post['ref']}."
        else:  # disable
            await ctx.service.set_comments_enabled(post["id"], False)
            reply = f"Comments disabled for {post['ref']}."
        await ctx.send(reply)


class LockCommand(_PostStateCommand):
    name = "/lock"
    action = "lock"


class UnlockCommand(_PostStateCommand):
    name = "/unlock"
    action = "unlock"


class EnableCommand(_PostStateCommand):
    name = "/enable"
    action = "enable"


class DisableCommand(_PostStateCommand):
    name = "/disable"
    action = "disable"


class SetAdminNameCommand(AdminCommand):
    name = "/setadminname"

    async def handle(self, ctx: AdminContext) -> None:
        if not ctx.is_admin:
            return
        name = ctx.args.strip()[:80]
        if not name:
            await ctx.send("Usage: /setadminname <name>")
        else:
            await ctx.repo.set_config("admin_display_name", name)
            await ctx.send("Public administrator name updated.")


class _ModerateCommand(AdminCommand):
    action: str

    async def handle(self, ctx: AdminContext) -> None:
        if not ctx.is_admin:
            return
        result = await ctx.service.moderate(ctx.args.strip(), self.action)
        await ctx.send("Comment updated." if result else "Comment not found.")


class HideCommand(_ModerateCommand):
    name = "/hide"
    action = "hide"


class RestoreCommand(_ModerateCommand):
    name = "/restore"
    action = "restore"


class ReplyCommand(AdminCommand):
    name = "/reply"

    async def handle(self, ctx: AdminContext) -> None:
        if not ctx.is_admin:
            return
        ref, _, text = ctx.args.partition(" ")
        channel_id = ctx.config.channel_id
        target = None
        if channel_id is not None and ref and text.strip():
            target = await ctx.repo.find_comment_post_id_in_channel(ref, channel_id)
        if target is None:
            await ctx.send("Usage: /reply <comment_ref> <text>")
            return
        post_id = target["post_id"]
        parent = await ctx.repo.resolve_comment_by_ref(post_id, ref)
        if parent is None or parent.get("parent_id") is not None:
            await ctx.send("Replies must target a top-level comment.")
            return
        admin = await ctx.service.upsert_user(ctx.user_id, None)
        name = await ctx.admin_display_name()
        await ctx.service.create_comment(
            post_id=post_id,
            author_id=admin["id"],
            text=text.strip(),
            display_name=name,
            is_admin=True,
            parent_id=parent["id"],
            idempotency_key=EntityFactory.new_idempotency_key(),
        )
        await ctx.send("Administrator reply posted.")


class CommentsCommand(AdminCommand):
    name = "/comments"

    async def handle(self, ctx: AdminContext) -> None:
        if not ctx.is_admin:
            return
        rows = await ctx.repo.list_recent_admin_comments(10)
        lines = [
            f"{r['public_ref']} · {r['display_name']} "
            f"(private Telegram ID {r['telegram_id']}): {str(r['text'])[:120]}"
            for r in rows
        ]
        await ctx.send("Recent comments:\n" + ("\n".join(lines) if lines else "None"))


class StatsCommand(AdminCommand):
    name = "/stats"

    async def handle(self, ctx: AdminContext) -> None:
        if not ctx.is_admin:
            return
        n = await ctx.repo.count_comments()
        await ctx.send(f"Comments: {n}")


class AdminCommandRegistry:
    """Registry mapping command names to command objects."""

    def __init__(self, commands: list[AdminCommand]) -> None:
        self._commands = {cmd.name: cmd for cmd in commands}

    async def dispatch(self, command: str, ctx: AdminContext) -> None:
        cmd = self._commands.get(command)
        if cmd is None:
            await ctx.send("Unknown command. Send /help.")
            return
        await cmd.handle(ctx)


def build_registry() -> AdminCommandRegistry:
    return AdminCommandRegistry(
        [
            StartCommand(),
            HelpCommand(),
            AttachCommand(),
            LockCommand(),
            UnlockCommand(),
            EnableCommand(),
            DisableCommand(),
            SetAdminNameCommand(),
            HideCommand(),
            RestoreCommand(),
            ReplyCommand(),
            CommentsCommand(),
            StatsCommand(),
        ]
    )


async def handle_admin_command(
    cmd: str,
    rest: str,
    user_id: int,
    env,
    fetch_fn,
    db: D1Database | None = None,
) -> None:
    """Compatibility entry point: build dependencies and dispatch."""
    config = Config(env)
    token = config.bot_token
    if not token:
        return
    if db is None:
        raw = getattr(env, "DB", None)
        if raw is None:
            return
        db = D1Database(raw)
    repo = CommentRepository(db)
    service = CommentService(repo)
    telegram = TelegramClient(fetch_fn, token)
    ctx = AdminContext(config, repo, service, telegram, int(user_id), rest)
    await build_registry().dispatch(cmd, ctx)
