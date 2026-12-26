import sqlite3
import tempfile
import unittest
from pathlib import Path
from neyrobot_prod.welcome_transfer import receive

class WelcomeImportTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/"wallet.db"
        with sqlite3.connect(self.path) as c:
            c.execute("CREATE TABLE wallet(user_id INTEGER PRIMARY KEY,usd REAL DEFAULT 0)")
            c.execute("INSERT INTO wallet VALUES(42,5)")
    def call(self,op="welcome-import",uid=42,job="a"*32,credits=100,scale=lambda n:n/100):
        return receive(self.path,op,uid,job,credits,scale)
    def balance(self):
        with sqlite3.connect(self.path) as c:
            return c.execute("SELECT usd FROM wallet WHERE user_id=42").fetchone()[0]
    def test_exactly_once_and_status(self):
        self.assertEqual(self.call("welcome-status")["state"],"missing")
        self.assertEqual(self.balance(),5)
        self.assertEqual(self.call()["state"],"imported")
        self.assertEqual(self.call()["state"],"imported")
        self.assertEqual(self.call("welcome-status")["state"],"imported")
        self.assertEqual(self.balance(),6)
    def test_conflicting_terms(self):
        self.call()
        self.assertEqual(self.call(job="b"*32)["state"],"conflict")
        self.assertEqual(self.call(credits=75)["state"],"conflict")
        self.assertEqual(self.call(uid=43)["state"],"conflict")
        self.assertEqual(self.balance(),6)
    def test_wrong_scale_and_amount(self):
        with self.assertRaises(ValueError): self.call(scale=lambda n:n)
        with self.assertRaises(ValueError): self.call(credits=101)
        self.assertEqual(self.balance(),5)
