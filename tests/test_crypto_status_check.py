"""Crypto Pay status checks: POST like createInvoice, clear diagnostics, no double credit."""
import asyncio
import logging
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx

from neyrobot_prod import credit_store_v201 as store
from neyrobot_prod import crypto_invoice_recovery_v1 as recovery
from neyrobot_prod.crypto_api import CryptoApiUnavailable, parse_response

URL = "https://pay.crypt.bot/api/getInvoices"


def response(status, body, content_type):
    return httpx.Response(status, content=body.encode(), headers={"content-type": content_type},
                          request=httpx.Request("POST", URL))


class FakeClient:
    def __init__(self, reply):
        self.reply, self.calls = reply, []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return None

    async def post(self, url, headers=None, json=None):
        self.calls.append((url, headers, json))
        return self.reply

    async def get(self, *args, **kwargs):
        raise AssertionError("status check must use POST")


class ParseResponseTests(unittest.TestCase):
    def test_non_json_answer_names_status_and_body_start(self):
        with self.assertRaises(CryptoApiUnavailable) as caught:
            parse_response(response(403, "<html><title>Attention Required</title></html>", "text/html"))
        message = str(caught.exception)
        self.assertIn("HTTP 403", message)
        self.assertIn("text/html", message)
        self.assertIn("Attention Required", message)

    def test_empty_body_is_reported(self):
        with self.assertRaises(CryptoApiUnavailable) as caught:
            parse_response(response(502, "", ""))
        self.assertIn("HTTP 502", str(caught.exception))


class StatusRequestTests(unittest.TestCase):
    def test_status_uses_post_json_and_keeps_token_out_of_errors(self):
        client = FakeClient(response(200, '{"ok": true, "result": {"items": [{"invoice_id": 7, "status": "active"}]}}',
                                     "application/json"))
        with patch.object(store.httpx, "AsyncClient", return_value=client):
            item = asyncio.run(store._crypto_status("secret-token", "7"))
        self.assertEqual("active", item["status"])
        url, headers, body = client.calls[0]
        self.assertEqual(URL, url)
        self.assertEqual({"invoice_ids": "7"}, body)
        self.assertEqual("secret-token", headers["Crypto-Pay-API-Token"])

        client = FakeClient(response(429, "Too Many Requests", "text/plain"))
        with patch.object(store.httpx, "AsyncClient", return_value=client):
            with self.assertRaises(CryptoApiUnavailable) as caught:
                asyncio.run(store._crypto_status("secret-token", "7"))
        self.assertNotIn("secret-token", str(caught.exception))


class ReconcileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = str(Path(self.tmp.name) / "test.db")
        self.mod = SimpleNamespace(DB_PATH=self.db, CRYPTO_PAY_API_TOKEN="test", _credits_to_usd=lambda n: n / 100)
        self.bot = SimpleNamespace(send_message=AsyncMock())
        recovery.register(self.db, "42", 123, 3000, 2790, "27.90", "USDT", "123:mid")

    def tearDown(self):
        self.tmp.cleanup()

    def status(self):
        from neyrobot_prod.db import connect
        with connect(self.db) as con:
            return con.execute("select status from crypto_store_invoices").fetchone()[0]

    def test_unavailable_api_logs_one_line_and_keeps_invoice_pending(self):
        async def check(token, invoice_id):
            raise CryptoApiUnavailable("CryptoBot HTTP 403, text/html: '<html>'")

        with self.assertLogs(recovery.log, level="WARNING") as logs:
            asyncio.run(recovery.reconcile_once(self.mod, self.bot, check))
        self.assertEqual(1, len(logs.records))
        self.assertEqual(logging.WARNING, logs.records[0].levelno)
        self.assertIsNone(logs.records[0].exc_info)
        self.assertEqual("pending", self.status())

    def test_later_success_credits_exactly_once(self):
        answers = [CryptoApiUnavailable("HTTP 502"),
                   {"invoice_id": 42, "status": "paid", "amount": "27.90", "asset": "USDT", "payload": "123:mid"}]

        async def check(token, invoice_id):
            answer = answers[0] if len(answers) == 1 else answers.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer

        with self.assertLogs(recovery.log, level="WARNING"):
            asyncio.run(recovery.reconcile_once(self.mod, self.bot, check))
        asyncio.run(recovery.reconcile_once(self.mod, self.bot, check))
        asyncio.run(recovery.reconcile_once(self.mod, self.bot, check))
        from neyrobot_prod.db import connect
        with connect(self.db) as con:
            self.assertEqual(30, con.execute("select usd from wallet where user_id=123").fetchone()[0])
            self.assertEqual(1, con.execute("select count(*) from payment_events").fetchone()[0])
        self.assertEqual("paid", self.status())
        self.bot.send_message.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
