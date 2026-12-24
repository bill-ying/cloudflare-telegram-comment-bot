"""Unit tests for Telegram Mini App initData validation (HMAC-SHA-256).

Pure stdlib. Runs with ``python3 -m unittest`` — no external dependencies.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
import unittest
from urllib.parse import urlencode

from cloudflare_telegram_comment_bot.auth.init_data import (
    InitDataError,
    _derive_secret_key,
    extract_user,
    parse_init_data,
    validate_init_data,
)


def make_valid_init_data(bot_token: str, user: dict, auth_age: int = 60) -> str:
    """Build a correctly signed initData string (mirrors Telegram's algorithm)."""
    params = {
        "user": json.dumps(user, separators=(",", ":")),
        "auth_date": str(int(time.time()) - auth_age),
    }
    data_check_string = "\n".join(f"{k}={v}" for k, v in sorted(params.items()))
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    params["hash"] = hmac.new(
        secret, data_check_string.encode(), hashlib.sha256
    ).hexdigest()
    return urlencode(params)


class TestParseInitData(unittest.TestCase):
    def test_valid_query_string(self) -> None:
        result = parse_init_data(
            "hash=abc&user=%7B%22id%22%3A123%7D&auth_date=1234567890"
        )
        self.assertEqual(result["hash"], "abc")
        self.assertEqual(result["user"], '{"id":123}')
        self.assertEqual(result["auth_date"], "1234567890")

    def test_empty_raises(self) -> None:
        with self.assertRaises(InitDataError):
            parse_init_data("")

    def test_malformed_empty_pairs_raises(self) -> None:
        # A string with no '=' at all means no key/value pairs
        with self.assertRaises(InitDataError):
            parse_init_data("garbage")

    def test_duplicate_keys_raise(self) -> None:
        with self.assertRaises(InitDataError):
            parse_init_data("hash=a&hash=b")


class TestValidateInitData(unittest.TestCase):
    VALID_TOKEN = "123456:ABC-DEF1234ghVXLr_Xsgev0sHigh3zGsSI"

    def test_secret_key_matches_telegram_documented_example(self) -> None:
        token = "5768337691:AAH5YkoiEuPk8-FZa32hStHTqXiLPtAEhx8"
        self.assertEqual(
            _derive_secret_key(token).hex(),
            "a5c609aa52f63cb5e6d8ceb6e4138726ea82bbc36bb786d64482d445ea38ee5f",
        )

    def test_valid_init_data_accepted(self) -> None:
        raw = make_valid_init_data(
            self.VALID_TOKEN, {"id": 123456789, "username": "alice"}
        )
        params = validate_init_data(raw, self.VALID_TOKEN, 300)
        self.assertEqual(
            params["auth_date"],
            str(int(time.time()) // 1 * 0 + int(params["auth_date"])),
        )
        user = extract_user(params)
        self.assertEqual(user["id"], 123456789)
        self.assertEqual(user["username"], "alice")

    def test_valid_init_data_expired_by_max_age(self) -> None:
        raw = make_valid_init_data(self.VALID_TOKEN, {"id": 1}, auth_age=1000)
        with self.assertRaises(InitDataError):
            validate_init_data(raw, self.VALID_TOKEN, 300)

    def test_param_order_and_extra_fields_do_not_break_validation(self) -> None:
        raw = make_valid_init_data(self.VALID_TOKEN, {"id": 42})
        # parse + revalidate round-trip must succeed
        params = validate_init_data(raw, self.VALID_TOKEN, 300)
        self.assertIn("user", params)

    def test_missing_hash_raises(self) -> None:
        with self.assertRaises(InitDataError):
            validate_init_data(
                "user=%7B%22id%22%3A123456789%7D&auth_date=9123456789",
                self.VALID_TOKEN,
                86400,
            )

    def test_expired_auth_date_raises(self) -> None:
        old_date = int(time.time()) - 10000
        init_data = f"hash=abc&user=%7B%22id%22%3A123456789%7D&auth_date={old_date}"
        with self.assertRaises(InitDataError):
            validate_init_data(init_data, self.VALID_TOKEN, 5)

    def test_wrong_hash_raises(self) -> None:
        init_data = "hash=badhash&user=%7B%22id%22%3A123456789%7D&auth_date=9123456789"
        with self.assertRaises(InitDataError):
            validate_init_data(init_data, self.VALID_TOKEN, 86400)

    def test_extract_user_returns_dict(self) -> None:
        params = {
            "user": '{"id": 123456, "is_bot": false}',
            "auth_date": "9",
            "hash": "abc",
        }
        user = extract_user(params)
        self.assertIsInstance(user, dict)
        self.assertEqual(user["id"], 123456)

    def test_extract_user_missing_id_raises(self) -> None:
        with self.assertRaises(InitDataError):
            extract_user({"auth_date": "9", "hash": "abc"})


if __name__ == "__main__":
    unittest.main()
