"""Cloudflare Python Workers entry point for package-relative imports."""

from cloudflare_telegram_comment_bot.worker import Default

__all__ = ["Default"]
