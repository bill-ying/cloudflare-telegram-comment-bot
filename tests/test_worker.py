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

        async def member_fetch(url, **kwargs):
            return TelegramResponse()

        self.member_fetch = member_fetch

    def _fetch_request(self, request, fetch_fn):
        return asyncio.run(worker.fetch(request, self.env, None, fetch_fn=fetch_fn))

    def test_public_discussion_has_no_private_identity_fields(self):
        self.db.seed_user(telegram_id=42, username="alice")
        self.db.seed_comment(
            "post-opaque-post", "user-42", "Hello", "@alice", "comment-ref"
        )
        auth = signed_init_data(
            {"id": 42, "username": "alice", "first_name": "Private"}
        )
        request = Request(headers={"Authorization": "tma " + auth})
        response = self._fetch_request(request, self.member_fetch)
        data = json.loads(response.body)
        self.assertEqual(data["comments"][0]["author"], "@alice")

        def public_values(value):
            if isinstance(value, dict):
                for key, item in value.items():
                    self.assertNotIn(key, {"telegram_id", "first_name"})
                    yield from public_values(item)
            elif isinstance(value, list):
                for item in value:
                    yield from public_values(item)
            else:
                yield value

        values = list(public_values(data))
        self.assertNotIn(42, values)
        self.assertNotIn("42", values)
        self.assertNotIn("user-42", values)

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
        response = self._fetch_request(request, self.member_fetch)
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
        response = self._fetch_request(request, self.member_fetch)
        self.assertEqual(response.status, 403)

    def test_missing_init_data_is_unauthorized(self):
        response = self._fetch_request(Request(), self.member_fetch)
        self.assertEqual(response.status, 401)

    def test_invalid_discussion_limit_returns_400(self):
        auth = signed_init_data({"id": 42, "username": "alice"})
        request = Request(
            url="https://comments.example/api/discussion?ref=opaque-post&limit=many",
            headers={"Authorization": "tma " + auth},
        )
        response = self._fetch_request(request, self.member_fetch)
        self.assertEqual(response.status, 400)

    def test_static_asset_response_status_is_preserved(self):
        class StaticResponse:
            status = 404
            headers = {"content-type": "text/plain"}

            async def text(self):
                return "not found"

        class Assets:
            async def fetch(self, request):
                return StaticResponse()

        self.env.ASSETS = Assets()
        response = self._fetch_request(
            Request(url="https://comments.example/app"), self.member_fetch
        )
        self.assertEqual(response.status, 404)
        self.assertEqual(response.body, "not found")

    def test_non_member_cannot_read_or_submit(self):
        async def left_fetch(url, **kwargs):
            return LeftMemberResponse()

        auth = signed_init_data({"id": 42, "username": "alice"})
        get_request = Request(headers={"Authorization": "tma " + auth})
        get_response = self._fetch_request(get_request, left_fetch)
        post_request = Request(
            method="POST",
            headers={"Authorization": "tma " + auth},
            body=json.dumps(
                {"text": "not allowed", "idempotency_key": "client-key-123456"}
            ),
        )
        post_response = self._fetch_request(post_request, left_fetch)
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
        first = self._fetch_request(request, self.member_fetch)
        second = self._fetch_request(request, self.member_fetch)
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
        response = self._fetch_request(request, capture_fetch)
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
        response = self._fetch_request(request, self.member_fetch)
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

        with patch.object(worker.App, "process_update", side_effect=fail_once):
            failed = self._fetch_request(request, self.member_fetch)
        self.assertEqual(failed.status, 500)
        self.assertIsNone(
            self.db.prepare("SELECT update_id FROM webhook_updates WHERE update_id = ?")
            .bind(7003)
            .first()
        )

        with patch.object(worker.App, "process_update", return_value=None):
            retried = self._fetch_request(request, self.member_fetch)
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
                }
            ),
        )
        response = self._fetch_request(request, self.member_fetch)
        self.assertEqual(response.status, 201)
        data = json.loads(response.body)
        self.assertFalse(data["comment"]["isAdmin"])
        self.assertEqual(data["comment"]["author"], "@alice")
        row = self.db.prepare("SELECT text FROM comments").first()
        self.assertEqual(row["text"], "Stored comment")


if __name__ == "__main__":
    unittest.main()
