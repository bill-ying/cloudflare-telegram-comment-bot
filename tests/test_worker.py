"""Worker HTTP/API checks with mocked Telegram calls and SQLite D1."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlencode

from cloudflare_telegram_comment_bot import worker
from tests.fakes.d1 import SqliteD1

TOKEN = "test-token"


def signed_init_data(user: dict) -> str:
    values = {
        "user": json.dumps(user, separators=(",", ":")),
        "auth_date": str(int(time.time())),
    }
    message = "\n".join(f"{key}={value}" for key, value in sorted(values.items()))
    key = hmac.new(b"WebAppData", TOKEN.encode(), hashlib.sha256).digest()
    values["hash"] = hmac.new(key, message.encode(), hashlib.sha256).hexdigest()
    return urlencode(values)


class Request:
    method = "GET"
    url = "https://comments.example/api/discussion?ref=opaque-post"
    headers = {}

    def __init__(self, method="GET", url=None, headers=None, body=None):
        self.method = method
        self.url = url or type(self).url
        self.headers = headers or {}
        self._body = body or ""

    async def text(self):
        return self._body


class TelegramResponse:
    async def text(self):
        return json.dumps({"ok": True, "result": {"status": "member"}})


class LeftMemberResponse:
    async def text(self):
        return json.dumps({"ok": True, "result": {"status": "left"}})


class TestWorkerAPI(unittest.TestCase):
    def setUp(self):
        self.db = SqliteD1()
        self.db.seed_post(ref="opaque-post", title="Topic")
        self.env = SimpleNamespace(
            DB=self.db,
            TELEGRAM_BOT_TOKEN=TOKEN,
            TELEGRAM_CHANNEL_ID="-1001234567890",
            ADMIN_TELEGRAM_USER_ID="99",
            ADMIN_DISPLAY_NAME="Channel Admin",
            TELEGRAM_WEBHOOK_SECRET="webhook-secret",
            MAX_COMMENT_LENGTH="50",
            INIT_DATA_MAX_AGE_SECONDS="300",
            PUBLIC_IDENTITY_MODE="username_or_pseudonym",
        )
        worker._global_fetch = lambda *args, **kwargs: _telegram_fetch(*args, **kwargs)

    def tearDown(self):
        worker._global_fetch = None

    def test_public_discussion_has_no_private_identity_fields(self):
        self.db.seed_user(telegram_id=42, username="alice")
        self.db.seed_comment(
            "post-opaque-post", "user-42", "Hello", "@alice", "comment-ref"
        )
        auth = signed_init_data(
            {"id": 42, "username": "alice", "first_name": "Private"}
        )
        request = Request(headers={"Authorization": "tma " + auth})
        response = asyncio.run(worker.fetch(request, self.env, None))
        data = json.loads(response.body)
        self.assertEqual(data["comments"][0]["author"], "@alice")
        encoded = json.dumps(data)
        self.assertNotIn("telegram_id", encoded)
        self.assertNotIn("first_name", encoded)
        self.assertNotIn("42", encoded)

    def test_cross_origin_comment_post_rejected(self):
        auth = signed_init_data({"id": 42, "username": "alice"})
        request = Request(
            method="POST",
            headers={
                "Authorization": "tma " + auth,
                "Origin": "https://attacker.example",
            },
            body=json.dumps({"text": "hello", "idempotency_key": "key-1"}),
        )
        response = asyncio.run(worker.fetch(request, self.env, None))
        self.assertEqual(response.status, 403)

    def test_js_like_headers_without_items_supported_on_api_routes(self):
        class JsHeaders:
            def __init__(self, values):
                self._values = {k.lower(): v for k, v in values.items()}

            def get(self, name):
                return self._values.get(name.lower())

        auth = signed_init_data({"id": 42, "username": "alice"})
        request = Request(
            method="POST",
            headers=JsHeaders(
                {
                    "Authorization": "tma " + auth,
                    "Origin": "https://attacker.example",
                }
            ),
            body=json.dumps({"text": "hello", "idempotency_key": "key-1"}),
        )
        response = asyncio.run(worker.fetch(request, self.env, None))
        self.assertEqual(response.status, 403)

    def test_missing_init_data_is_unauthorized(self):
        response = asyncio.run(worker.fetch(Request(), self.env, None))
        self.assertEqual(response.status, 401)

    def test_non_member_cannot_read_or_submit(self):
        auth = signed_init_data({"id": 42, "username": "alice"})
        worker._global_fetch = lambda *args, **kwargs: _left_member_fetch(
            *args, **kwargs
        )
        get_request = Request(headers={"Authorization": "tma " + auth})
        get_response = asyncio.run(worker.fetch(get_request, self.env, None))
        post_request = Request(
            method="POST",
            headers={"Authorization": "tma " + auth},
            body=json.dumps(
                {"text": "not allowed", "idempotency_key": "client-key-123456"}
            ),
        )
        post_response = asyncio.run(worker.fetch(post_request, self.env, None))
        self.assertEqual(get_response.status, 403)
        self.assertEqual(post_response.status, 403)
        self.assertIsNone(self.db.prepare("SELECT id FROM comments").first())

    def test_webhook_secret_and_update_idempotency(self):
        request = Request(
            method="POST",
            url="https://comments.example/webhook",
            headers={"X-Telegram-Bot-Api-Secret-Token": "webhook-secret"},
            body=json.dumps({"update_id": 7001}),
        )
        first = asyncio.run(worker.fetch(request, self.env, None))
        second = asyncio.run(worker.fetch(request, self.env, None))
        self.assertEqual(json.loads(first.body)["status"], "ok")
        self.assertEqual(json.loads(second.body)["status"], "duplicate")

    def test_webhook_start_command_sends_reply(self):
        sent = []

        class OkMessageResponse:
            async def text(self):
                return json.dumps({"ok": True, "result": {"message_id": 1}})

        async def capture_fetch(url, **kwargs):
            sent.append((url, kwargs))
            return OkMessageResponse()

        worker._global_fetch = capture_fetch
        request = Request(
            method="POST",
            url="https://comments.example/webhook",
            headers={"X-Telegram-Bot-Api-Secret-Token": "webhook-secret"},
            body=json.dumps(
                {
                    "update_id": 7003,
                    "message": {
                        "chat": {"id": 99, "type": "private"},
                        "from": {"id": 99},
                        "text": "/start",
                    },
                }
            ),
        )
        response = asyncio.run(worker.fetch(request, self.env, None))
        self.assertEqual(response.status, 200)
        self.assertEqual(len(sent), 1)
        url, kwargs = sent[0]
        self.assertTrue(url.endswith("/sendMessage"))
        self.assertIsInstance(kwargs["body"], str)
        payload = json.loads(kwargs["body"])
        self.assertEqual(payload["chat_id"], 99)
        self.assertIn("Admin commands:", payload["text"])

    def test_entrypoint_shim_exports_default(self):
        import entry

        self.assertIs(entry.Default, worker.Default)

    def test_invalid_webhook_secret_is_rejected(self):
        request = Request(
            method="POST",
            url="https://comments.example/webhook",
            headers={"X-Telegram-Bot-Api-Secret-Token": "wrong"},
            body=json.dumps({"update_id": 7002}),
        )
        response = asyncio.run(worker.fetch(request, self.env, None))
        self.assertEqual(response.status, 401)

    def test_webhook_processing_failure_can_be_retried(self):
        request = Request(
            method="POST",
            url="https://comments.example/webhook",
            headers={"X-Telegram-Bot-Api-Secret-Token": "webhook-secret"},
            body=json.dumps({"update_id": 7003}),
        )

        async def fail_once(*args, **kwargs):
            raise RuntimeError("temporary failure")

        with patch.object(worker, "_process_update", side_effect=fail_once):
            failed = asyncio.run(worker.fetch(request, self.env, None))
        self.assertEqual(failed.status, 500)
        self.assertIsNone(
            self.db.prepare("SELECT update_id FROM webhook_updates WHERE update_id = ?")
            .bind(7003)
            .first()
        )

        with patch.object(worker, "_process_update", return_value=None):
            retried = asyncio.run(worker.fetch(request, self.env, None))
        self.assertEqual(retried.status, 200)
        self.assertEqual(json.loads(retried.body)["status"], "ok")

    def test_comment_is_stored_when_admin_notification_fails(self):
        auth = signed_init_data({"id": 42, "username": "alice"})
        request = Request(
            method="POST",
            headers={"Authorization": "tma " + auth},
            body=json.dumps(
                {
                    "text": "Stored comment",
                    "idempotency_key": "client-key-123456",
                    "is_admin": True,
                    "display_name": "Forged Admin",
                }
            ),
        )

        async def fail_notification(*args, **kwargs):
            raise RuntimeError("mock Telegram failure")

        previous = worker._tg_send_message
        worker._tg_send_message = fail_notification
        try:
            response = asyncio.run(worker.fetch(request, self.env, None))
        finally:
            worker._tg_send_message = previous
        self.assertEqual(response.status, 201)
        data = json.loads(response.body)
        self.assertFalse(data["comment"]["isAdmin"])
        self.assertEqual(data["comment"]["author"], "@alice")
        row = self.db.prepare("SELECT text FROM comments").first()
        self.assertEqual(row["text"], "Stored comment")


async def _telegram_fetch(*args, **kwargs):
    return TelegramResponse()


async def _left_member_fetch(*args, **kwargs):
    return LeftMemberResponse()


if __name__ == "__main__":
    unittest.main()
