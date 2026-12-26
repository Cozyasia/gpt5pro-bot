# -*- coding: utf-8 -*-
"""Owner tools on a temporary DB: never touches live balances."""
from __future__ import annotations

import asyncio
import os
import sqlite3
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path

from neyrobot_prod import owner_tools as ot

OWNER = 777


def fake_main(db_path: str):
    m = types.ModuleType("main")
    m.OWNER_ID = OWNER
    m.DB_PATH = db_path
    m._credits_to_usd = lambda c: c / 100.0
    m._usd_to_credits = lambda u: u * 100.0

    def total(uid):
        con = sqlite3.connect(db_path)
        row = con.execute("SELECT usd FROM wallet WHERE user_id=?", (uid,)).fetchone()
        con.close()
        return float(row[0]) if row else 0.0

    m._wallet_total_get = total
    return m


class Msg:
    def __init__(self):
        self.texts = []

    async def reply_text(self, text, **kw):
        self.texts.append(text)


def call(cmd, uid, args):
    msg = Msg()
    update = types.SimpleNamespace(effective_user=types.SimpleNamespace(id=uid), effective_message=msg)
    asyncio.run(cmd(update, types.SimpleNamespace(args=args)))
    return msg.texts


class OwnerToolsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "subs.db")
        con = sqlite3.connect(self.db)
        con.execute("CREATE TABLE wallet (user_id INTEGER PRIMARY KEY, usd REAL DEFAULT 0.0)")
        con.execute("""CREATE TABLE credit_ledger (tx_id TEXT PRIMARY KEY, user_id INTEGER NOT NULL, feature TEXT NOT NULL,
            engine TEXT NOT NULL, provider_cost_usd REAL NOT NULL, retail_usd REAL NOT NULL, credits REAL NOT NULL,
            status TEXT NOT NULL, metadata_json TEXT, created_ts INTEGER NOT NULL, updated_ts INTEGER NOT NULL)""")
        con.commit(); con.close()
        self.saved = sys.modules.get("main")
        sys.modules["main"] = fake_main(self.db)
        ot._PAYTEST.clear()

    def tearDown(self):
        if self.saved is None:
            sys.modules.pop("main", None)
        else:
            sys.modules["main"] = self.saved
        ot._PAYTEST.clear()
        self.tmp.cleanup()

    def rows(self, sql):
        con = sqlite3.connect(self.db)
        out = con.execute(sql).fetchall()
        con.close()
        return out

    def test_grant_adds_credits_and_audit_row(self):
        texts = call(ot.cmd_grant, OWNER, ["100"])
        self.assertIn("Начислено 100 кр. вам. Баланс: 100 кр.", texts[-1])
        self.assertEqual(self.rows("SELECT usd FROM wallet WHERE user_id=777"), [(1.0,)])
        audit = self.rows("SELECT user_id, feature, engine, credits, status, provider_cost_usd FROM credit_ledger")
        self.assertEqual(audit, [(777, "admin_grant", "owner", 100.0, "admin_grant", 0.0)])

    def test_grant_to_another_user(self):
        call(ot.cmd_grant, OWNER, ["50", "42"])
        self.assertEqual(self.rows("SELECT user_id, usd FROM wallet"), [(42, 0.5)])

    def test_grant_limits_and_format(self):
        self.assertIn("Формат", call(ot.cmd_grant, OWNER, [])[-1])
        self.assertIn("Формат", call(ot.cmd_grant, OWNER, ["сто"])[-1])
        self.assertIn("от 1 до", call(ot.cmd_grant, OWNER, ["0"])[-1])
        self.assertIn("от 1 до", call(ot.cmd_grant, OWNER, [str(ot.MAX_GRANT_CREDITS + 1)])[-1])
        self.assertEqual(self.rows("SELECT COUNT(*) FROM credit_ledger"), [(0,)])

    def test_non_owner_is_ignored(self):
        self.assertEqual(call(ot.cmd_grant, 5, ["100"]), [])
        self.assertEqual(call(ot.cmd_paytest, 5, ["on"]), [])
        self.assertFalse(ot.paytest_active(5))
        self.assertEqual(self.rows("SELECT COUNT(*) FROM wallet"), [(0,)])

    def test_failed_ledger_write_rolls_back_wallet(self):
        con = sqlite3.connect(self.db); con.execute("DROP TABLE credit_ledger"); con.commit(); con.close()
        with self.assertRaises(sqlite3.OperationalError):
            ot.grant_credits(sys.modules["main"], OWNER, 100, OWNER)
        self.assertEqual(self.rows("SELECT COUNT(*) FROM wallet WHERE usd > 0"), [(0,)])

    def test_paytest_on_off_and_expiry(self):
        self.assertIn("включён на 1 час", call(ot.cmd_paytest, OWNER, ["on"])[-1])
        self.assertTrue(ot.paytest_active(OWNER))
        self.assertIn("осталось", call(ot.cmd_paytest, OWNER, [])[-1])
        call(ot.cmd_paytest, OWNER, ["off"])
        self.assertFalse(ot.paytest_active(OWNER))
        ot._PAYTEST[OWNER] = time.time() - 1
        self.assertFalse(ot.paytest_active(OWNER))
        self.assertNotIn(OWNER, ot._PAYTEST)

    def test_main_hooks(self):
        main = (Path(__file__).resolve().parents[1] / "main.py").read_text(encoding="utf-8")
        unlim = main[main.index("def is_unlimited("):main.index("def is_promo_unlim_gpt(")]
        self.assertLess(unlim.index("if paytest_active(user_id):"), unlim.index("FORCE_OWNER_UNLIM and OWNER_ID"))
        self.assertIn("and not _paytest_active(user_id):", main)
        self.assertIn('CommandHandler("paytest", cmd_paytest)', main)
        self.assertIn('CommandHandler("grant", cmd_grant)', main)


if __name__ == "__main__":
    unittest.main()
