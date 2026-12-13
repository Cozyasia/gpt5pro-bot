import tempfile
import sqlite3
import unittest
from pathlib import Path
from neyrobot_prod.shared_topup import register_route,destination,deliver
from neyrobot_prod.web_payment_audit import inspect_payments

class SharedTopupTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db=Path(self.tmp.name)/"wallet.db"
        with sqlite3.connect(self.db) as c:
            c.executescript("""CREATE TABLE wallet(user_id INTEGER PRIMARY KEY,usd REAL DEFAULT 0);
            CREATE TABLE marketplace_topup_outbox(provider,payment_id PRIMARY KEY,user_id,credits,amount_rub,status,attempts INTEGER DEFAULT 0,last_error,delivered_ts,updated_ts);
            CREATE TABLE payment_events(provider,payment_id,provider_charge_id,kind,status);
            CREATE TABLE credit_ledger(status,retail_usd);
            INSERT INTO wallet VALUES(42,5);
            INSERT INTO marketplace_topup_outbox(provider,payment_id,user_id,credits,amount_rub,status) VALUES('yookassa','a',42,1000,990,'paid_pending_delivery');""")
            register_route(c,"a",True)
    def balance(self):
        with sqlite3.connect(self.db) as c:
            return c.execute("SELECT usd FROM wallet WHERE user_id=42").fetchone()[0]
    def test_paid_exactly_once_and_immutable_route(self):
        with sqlite3.connect(self.db) as c:
            register_route(c,"a",False)
        self.assertEqual(destination(self.db,"a"),"shared")
        self.assertTrue(deliver(self.db,"a",lambda n:n/100))
        self.assertFalse(deliver(self.db,"a",lambda n:n/100))
        self.assertEqual(self.balance(),15)
        audit=inspect_payments(self.db,"test")
        self.assertEqual(audit["outbox"]["delivered"],0)
        self.assertEqual(audit["shared_delivered"],1)
        self.assertEqual(audit["shared_invalid"],0)
    def test_unpaid_or_legacy_blocked(self):
        with sqlite3.connect(self.db) as c:
            c.execute("UPDATE marketplace_topup_outbox SET status='awaiting_payment'")
        with self.assertRaises(ValueError): deliver(self.db,"a",lambda n:n/100)
        self.assertEqual(destination(self.db,"legacy"),"web")
        self.assertEqual(self.balance(),5)
    def test_duplicate_other_route_blocked(self):
        with sqlite3.connect(self.db) as c:
            c.execute("INSERT INTO payment_events VALUES('yookassa','a',NULL,'credit_topup','processed')")
        with self.assertRaises(ValueError): deliver(self.db,"a",lambda n:n/100)
        self.assertEqual(self.balance(),5)
    def test_wrong_conversion_no_credit(self):
        with self.assertRaises(ValueError): deliver(self.db,"a",lambda n:n)
        self.assertEqual(self.balance(),5)
