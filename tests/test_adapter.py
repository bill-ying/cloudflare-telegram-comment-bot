"""Unit tests for D1Database adapter contract."""

from __future__ import annotations

import unittest

from cloudflare_telegram_comment_bot.db.adapter import (
    D1Database,
    row_to_dict,
    rows_to_dicts,
)
from tests.fakes.d1 import SqliteD1


class TestRowHelpers(unittest.TestCase):
    def test_row_to_dict_with_dict(self):
        self.assertEqual(row_to_dict({"a": 1}), {"a": 1})

    def test_row_to_dict_with_none(self):
        self.assertIsNone(row_to_dict(None))

    def test_rows_to_dicts_with_d1_result(self):
        result = {"results": [{"id": "1"}, {"id": "2"}], "success": True, "meta": {}}
        self.assertEqual(rows_to_dicts(result), [{"id": "1"}, {"id": "2"}])

    def test_rows_to_dicts_empty(self):
        self.assertEqual(rows_to_dicts(None), [])
        self.assertEqual(rows_to_dicts([]), [])


class TestD1Database(unittest.TestCase):
    def setUp(self):
        self.d1 = SqliteD1()
        self.adapter = D1Database(self.d1)

    async def insert_user(self):
        await self.adapter.run(
            "INSERT INTO users (id, telegram_id, username, pseudonym, first_seen, last_seen) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            "u_1",
            123,
            "alice",
            "Member abc",
            100,
            100,
        )

    def test_first_returns_row_dict(self):
        import asyncio

        async def run():
            await self.insert_user()
            row = await self.adapter.first(
                "SELECT id, username FROM users WHERE telegram_id = ?", 123
            )
            return row

        row = asyncio.run(run())
        self.assertEqual(row["id"], "u_1")
        self.assertEqual(row["username"], "alice")

    def test_first_returns_none_when_missing(self):
        import asyncio

        row = asyncio.run(
            self.adapter.first("SELECT id FROM users WHERE telegram_id = ?", 999)
        )
        self.assertIsNone(row)

    def test_all_returns_list(self):
        import asyncio

        async def run():
            await self.insert_user()
            rows = await self.adapter.all(
                "SELECT id FROM users WHERE telegram_id = ?", 123
            )
            return rows

        rows = asyncio.run(run())
        self.assertEqual(len(rows), 1)

    def test_run_executes_statement(self):
        import asyncio

        async def run():
            await self.insert_user()
            row = await self.adapter.first(
                "SELECT username FROM users WHERE telegram_id = ?", 123
            )
            return row

        row = asyncio.run(run())
        self.assertEqual(row["username"], "alice")

    def test_batch_executes_statements(self):
        import asyncio

        async def run():
            await self.adapter.run(
                "INSERT INTO users (id, telegram_id, username, pseudonym, first_seen, last_seen) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                "u_2",
                456,
                "bob",
                "Member def",
                100,
                100,
            )
            stmts = [
                self.d1.prepare("SELECT id FROM users WHERE telegram_id = ?").bind(456),
            ]
            return await self.adapter.batch(stmts)

        results = asyncio.run(run())
        self.assertEqual(len(results), 1)


if __name__ == "__main__":
    unittest.main()
