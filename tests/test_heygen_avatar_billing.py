# -*- coding: utf-8 -*-
"""HeyGen avatar: price shown, credits reserved before the paid call,
charged only after delivery, released on any failure.  No network, no real
wallet: a fake runtime module stands in for main.py."""
from __future__ import annotations

import asyncio
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

from neyrobot_prod import heygen_talking_avatar as hg


class FakeLedger:
    def __init__(self, available_usd: float = 100.0, unlimited: bool = False):
        self.available_usd = available_usd
        self.unlimited = unlimited
        self.reserved: list[tuple] = []
        self.committed: list[str] = []
        self.released: list[str] = []

    def module(self, db_path: str):
        m = types.ModuleType("main")
        m.BOT_TOKEN = "x"
        m.DB_PATH = db_path
        m.is_unlimited = lambda uid, username=None: self.unlimited
        m._retail_credits = lambda cost: int(round(cost * 100 * 2.5))
        m._credits_to_usd = lambda credits: credits / 100.0
        m._usd_to_credits = lambda usd: usd * 100.0

        def reserve(uid, engine, feature, cost, retail_usd, meta=None):
            if retail_usd > self.available_usd:
                return None, self.available_usd
            self.reserved.append((uid, engine, feature, cost, retail_usd, meta))
            return "tx-1", self.available_usd

        m._credit_reserve = reserve
        m._credit_commit = lambda tx: self.committed.append(tx) or True
        m._credit_release = lambda tx, status="released": self.released.append(tx) or True
        return m


class Msg:
    def __init__(self):
        self.texts: list[str] = []
        self.markups: list = []

    async def reply_text(self, text, **kw):
        self.texts.append(text)
        self.markups.append(kw.get("reply_markup"))


class Bot:
    def __init__(self, fail_send: bool = False):
        self.fail_send = fail_send
        self.videos: list = []
        self.messages: list = []

    async def send_video(self, **kw):
        if self.fail_send:
            raise RuntimeError("telegram down")
        self.videos.append(kw)

    async def send_message(self, **kw):
        self.messages.append(kw)


SCRIPT = "Привет! " * 20  # 160 chars -> 13 s


class HeyGenBillingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "subs.db")
        self.saved_main = sys.modules.get("main")
        os.environ["HEYGEN_API_KEY"] = "test-key"
        os.environ.pop("HEYGEN_AVATAR_USD_PER_MIN", None)

    def tearDown(self):
        if self.saved_main is None:
            sys.modules.pop("main", None)
        else:
            sys.modules["main"] = self.saved_main
        os.environ.pop("HEYGEN_API_KEY", None)
        self.tmp.cleanup()

    def install(self, ledger: FakeLedger):
        sys.modules["main"] = ledger.module(self.db)

    def state(self):
        return {
            "avatars": [hg.Avatar("a1", "Анна")],
            "voices": [hg.Voice("v1", "Голос")],
            "avatar_index": 0,
            "voice_index": 0,
            "script": SCRIPT.strip(),
        }

    def context(self, state, bot=None):
        return types.SimpleNamespace(user_data={hg.FLOW_KEY: state}, bot=bot or Bot())

    def update(self, msg):
        return types.SimpleNamespace(
            callback_query=types.SimpleNamespace(message=msg),
            effective_user=types.SimpleNamespace(id=7, username="u"),
            effective_chat=types.SimpleNamespace(id=7),
        )

    def run_confirm(self, ledger, *, create=None, poll=None, bot=None):
        self.install(ledger)
        st = self.state()
        msg = Msg()
        asyncio.run(hg._show_confirmation(msg, st, 7, "u"))
        ctx = self.context(st, bot)
        tasks: list = []
        create = create or mock.AsyncMock(return_value="vid-1")
        poll = poll or mock.AsyncMock(return_value="https://example.test/v.mp4")

        async def go():
            with mock.patch("neyrobot_prod.heygen_adapter.create_presenter_video", create), \
                 mock.patch("neyrobot_prod.heygen_adapter.poll_presenter_video", poll), \
                 mock.patch.object(hg.asyncio, "create_task", side_effect=lambda c: tasks.append(c)):
                await hg._confirm(self.update(msg), ctx, st)
                for coro in tasks:
                    await coro

        asyncio.run(go())
        return msg, create, ctx

    def test_estimate_and_cost(self):
        self.assertEqual(hg.estimate_seconds("а" * 130), 10)
        self.assertEqual(hg.estimate_seconds("коротко"), hg.MIN_SECONDS)
        self.assertAlmostEqual(hg.provider_cost_usd("а" * 130), round(10 * 4.83 / 60, 4))
        os.environ["HEYGEN_AVATAR_USD_PER_MIN"] = "1.2"
        try:
            self.assertAlmostEqual(hg.provider_cost_usd("а" * 130), 0.2)
        finally:
            os.environ.pop("HEYGEN_AVATAR_USD_PER_MIN", None)

    def test_confirmation_shows_price_before_launch(self):
        self.install(FakeLedger())
        msg, st = Msg(), self.state()
        asyncio.run(hg._show_confirmation(msg, st, 7, "u"))
        self.assertIn("Стоимость:", msg.texts[-1])
        self.assertIn(f"{st['quote']['credits']} кр.", msg.texts[-1])
        self.assertIn("после доставки", msg.texts[-1])

    def test_success_reserves_then_charges_after_delivery(self):
        ledger = FakeLedger()
        bot = Bot()
        _msg, create, _ctx = self.run_confirm(ledger, bot=bot)
        self.assertEqual(len(ledger.reserved), 1)
        self.assertEqual(ledger.reserved[0][1:3], ("heygen", "heygen_avatar"))
        create.assert_awaited_once()
        self.assertEqual(len(bot.videos), 1)
        self.assertEqual(ledger.committed, ["tx-1"])
        self.assertEqual(ledger.released, [])

    def test_failed_delivery_releases_and_never_charges(self):
        ledger = FakeLedger()
        self.run_confirm(ledger, bot=Bot(fail_send=True))
        self.assertEqual(ledger.committed, [])
        self.assertEqual(ledger.released, ["tx-1"])

    def test_provider_error_releases(self):
        ledger = FakeLedger()
        self.run_confirm(ledger, create=mock.AsyncMock(side_effect=RuntimeError("500")))
        self.assertEqual(ledger.committed, [])
        self.assertEqual(ledger.released, ["tx-1"])

    def test_insufficient_credits_never_calls_provider(self):
        ledger = FakeLedger(available_usd=0.0)
        msg, create, _ctx = self.run_confirm(ledger)
        create.assert_not_awaited()
        self.assertTrue(any("Недостаточно кредитов" in t for t in msg.texts))
        self.assertEqual(ledger.reserved, [])

    def test_unlimited_user_runs_without_reserve(self):
        ledger = FakeLedger(unlimited=True)
        _msg, create, _ctx = self.run_confirm(ledger)
        create.assert_awaited_once()
        self.assertEqual(ledger.reserved, [])
        self.assertEqual(ledger.committed, [])

    def test_no_billing_runtime_blocks_paid_call(self):
        sys.modules.pop("main", None)
        # Preferences go to a temporary DB, never to the default /data path.
        with tempfile.TemporaryDirectory() as td, \
                mock.patch.dict(os.environ, {"HEYGEN_PREFERENCES_DB_PATH": os.path.join(td, "prefs.db")}), \
                mock.patch.dict(sys.modules, {"__main__": types.ModuleType("__main__")}):
            msg, st = Msg(), self.state()
            asyncio.run(hg._show_confirmation(msg, st, 7, "u"))
        self.assertIn("недоступна", msg.texts[-1])
        self.assertNotIn("quote", st)


if __name__ == "__main__":
    unittest.main()
