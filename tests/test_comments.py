"""Async comment repository tests using real SQLite semantics."""

from __future__ import annotations

import asyncio
import unittest

from cloudflare_telegram_comment_bot.comments.service import (
    check_rate_limit,
    create_comment,
    list_comments,
    moderate_comment,
    resolve_comment_by_ref,
    resolve_post,
    set_comments_enabled,
    set_post_locked,
    upsert_user,
)
from tests.fakes.d1 import SqliteD1


def run(coro):
    return asyncio.run(coro)


class TestCommentService(unittest.TestCase):
    def setUp(self):
        self.db = SqliteD1()
        self.author = self.db.seed_user(telegram_id=123456, username="alice")
        self.post = self.db.seed_post(ref="postref0001", title="My Test Post")

    def test_post_resolution_is_scoped_to_channel(self):
        post = run(resolve_post(self.db, -1001234567890, "postref0001"))
        self.assertEqual(post["id"], self.post)
        self.assertIsNone(run(resolve_post(self.db, 2, "postref0001")))

    def test_create_reply_retry_and_parent_post_scope(self):
        parent, created = run(
            create_comment(
                self.db,
                self.post,
                self.author,
                "Parent",
                "@alice",
                idempotency_key="one",
            )
        )
        self.assertTrue(created)
        reply, created = run(
            create_comment(
                self.db,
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
            create_comment(
                self.db,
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
                create_comment(
                    self.db, other, self.author, "bad", "@alice", parent_id=parent["id"]
                )
            )

    def test_comment_pages_and_tombstone_moderation(self):
        comment, _ = run(
            create_comment(self.db, self.post, self.author, "Private body", "@alice")
        )
        hidden = run(moderate_comment(self.db, comment["public_ref"], "hide"))
        self.assertEqual(hidden["text"], "Private body")
        self.assertEqual(hidden["status"], 0)
        restored = run(moderate_comment(self.db, comment["public_ref"], "restore"))
        self.assertEqual(restored["status"], 1)
        self.assertEqual(restored["text"], "Private body")
        self.assertIsNone(
            run(resolve_comment_by_ref(self.db, "wrong-post", comment["public_ref"]))
        )

    def test_locks_and_enabled_flag(self):
        run(set_post_locked(self.db, self.post, True))
        run(set_comments_enabled(self.db, self.post, False))
        row = (
            self.db.prepare("SELECT locked, comment_enabled FROM posts WHERE id = ?")
            .bind(self.post)
            .first()
        )
        self.assertEqual((row["locked"], row["comment_enabled"]), (1, 0))

    def test_user_pseudonym_is_stable_and_username_updates(self):
        first = run(upsert_user(self.db, 123456, "alice"))
        second = run(upsert_user(self.db, 123456, "alice_new"))
        self.assertEqual(first["id"], second["id"])
        self.assertEqual(first["pseudonym"], second["pseudonym"])
        self.assertEqual(second["username"], "alice_new")
        self.assertTrue(second["pseudonym"].startswith("Member "))

    def test_list_limit_is_bounded(self):
        run(create_comment(self.db, self.post, self.author, "One", "@alice"))
        self.assertEqual(len(run(list_comments(self.db, self.post, limit=1000))), 1)

    def test_creation_rate_limit(self):
        self.assertTrue(run(check_rate_limit(self.db, self.author, limit=1)))
        self.assertFalse(run(check_rate_limit(self.db, self.author, limit=1)))


if __name__ == "__main__":
    unittest.main()
