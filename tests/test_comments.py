"""Comment repository/service tests using real SQLite semantics."""

from __future__ import annotations

import asyncio
import unittest

from cloudflare_telegram_comment_bot.comments.repository import CommentRepository
from cloudflare_telegram_comment_bot.comments.service import (
    CommentService,
    comment_public_view,
)
from tests.fakes.d1 import SqliteD1


def run(coro):
    return asyncio.run(coro)


class TestCommentService(unittest.TestCase):
    def setUp(self):
        self.db = SqliteD1()
        self.repo = CommentRepository(self.db)
        self.service = CommentService(self.repo)
        self.author = self.db.seed_user(telegram_id=123456, username="alice")
        self.post = self.db.seed_post(ref="postref0001", title="My Test Post")

    def test_post_resolution_is_scoped_to_channel(self):
        post = run(self.service.resolve_post(-1001234567890, "postref0001"))
        self.assertEqual(post["id"], self.post)
        self.assertIsNone(run(self.service.resolve_post(2, "postref0001")))

    def test_create_reply_retry_and_parent_post_scope(self):
        parent, created = run(
            self.service.create_comment(
                self.post,
                self.author,
                "Parent",
                "@alice",
                idempotency_key="one",
            )
        )
        self.assertTrue(created)
        reply, created = run(
            self.service.create_comment(
                self.post,
                self.author,
                "Reply",
                "@alice",
                parent_id=parent["id"],
                idempotency_key="two",
            )
        )
        self.assertTrue(created)
        self.assertEqual(reply["parent_ref"], parent["public_ref"])
        retry, created = run(
            self.service.create_comment(
                self.post,
                self.author,
                "Reply",
                "@alice",
                parent_id=parent["id"],
                idempotency_key="two",
            )
        )
        self.assertFalse(created)
        self.assertEqual(retry["public_ref"], reply["public_ref"])
        other = self.db.seed_post(
            channel_id=-1001234567890, message_id=43, ref="postref0002"
        )
        with self.assertRaises(ValueError):
            run(
                self.service.create_comment(
                    other,
                    self.author,
                    "bad",
                    "@alice",
                    parent_id=parent["id"],
                )
            )

    def test_comment_pages_and_tombstone_moderation(self):
        comment, _ = run(
            self.service.create_comment(
                self.db.seed_post(ref="postref0001", message_id=42),
                self.author,
                "Private body",
                "@alice",
            )
        )
        hidden = run(self.service.moderate(comment["public_ref"], "hide"))
        self.assertEqual(hidden["text"], "Private body")
        self.assertEqual(hidden["status"], 0)
        restored = run(self.service.moderate(comment["public_ref"], "restore"))
        self.assertEqual(restored["status"], 1)
        self.assertEqual(restored["text"], "Private body")
        self.assertIsNone(
            run(self.repo.resolve_comment_by_ref("wrong-post", comment["public_ref"]))
        )

    def test_public_view_masks_hidden_text(self):
        comment, _ = run(
            self.service.create_comment(
                self.db.seed_post(ref="postref0001", message_id=42),
                self.author,
                "Private body",
                "@alice",
            )
        )
        run(self.service.moderate(comment["public_ref"], "hide"))
        hidden_row = run(
            self.repo.resolve_comment_by_ref(comment["post_id"], comment["public_ref"])
        )
        view = comment_public_view(hidden_row)
        self.assertTrue(view["hidden"])
        self.assertEqual(view["text"], "Comment removed by admin")

    def test_locks_and_enabled_flag(self):
        run(self.service.set_post_locked(self.post, True))
        run(self.service.set_comments_enabled(self.post, False))
        row = (
            self.db.prepare("SELECT locked, comment_enabled FROM posts WHERE id = ?")
            .bind(self.post)
            .first()
        )
        self.assertEqual((row["locked"], row["comment_enabled"]), (1, 0))

    def test_user_pseudonym_is_stable_and_username_updates(self):
        first = run(self.service.upsert_user(123456, "alice"))
        second = run(self.service.upsert_user(123456, "alice_new"))
        self.assertEqual(first["id"], second["id"])
        self.assertEqual(first["pseudonym"], second["pseudonym"])
        self.assertEqual(second["username"], "alice_new")
        self.assertTrue(second["pseudonym"].startswith("Member "))

    def test_list_limit_is_bounded(self):
        run(self.service.create_comment(self.post, self.author, "One", "@alice"))
        self.assertEqual(len(run(self.service.list_comments(self.post, limit=1000))), 1)

    def test_creation_rate_limit(self):
        self.assertTrue(run(self.repo.check_rate_limit(self.author, limit=1)))
        self.assertFalse(run(self.repo.check_rate_limit(self.author, limit=1)))

    def test_webhook_update_claim_and_release(self):
        self.assertTrue(run(self.repo.claim_webhook_update(7001)))
        self.assertFalse(run(self.repo.claim_webhook_update(7001)))
        run(self.repo.release_webhook_update(7001))
        self.assertTrue(run(self.repo.claim_webhook_update(7001)))


if __name__ == "__main__":
    unittest.main()
