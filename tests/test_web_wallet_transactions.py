import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from neyrobot_prod.web_wallet_transactions import transact, debit_available

class SharedWalletTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=Path(self.tmp.name)/"wallet.db"
        with sqlite3.connect(self.path) as db:
            db.executescript("CREATE TABLE wallet(user_id INTEGER PRIMARY KEY,usd REAL); CREATE TABLE credit_ledger(tx_id TEXT PRIMARY KEY,user_id INTEGER,feature TEXT,engine TEXT,provider_cost_usd REAL,retail_usd REAL,credits REAL,status TEXT,metadata_json TEXT,created_ts INTEGER,updated_ts INTEGER); INSERT INTO wallet VALUES(7,10),(8,5);")
    def tearDown(self):
        self.tmp.cleanup()
    def tx(self,op,job="a"*32,credits=600,uid=7,unlimited=False):
        return transact(self.path,op,uid,job,credits,lambda x:x/100,unlimited)["state"]
    def balance(self,uid=7):
        with sqlite3.connect(self.path) as db:
            return db.execute("SELECT usd FROM wallet WHERE user_id=?",(uid,)).fetchone()[0]
    def test_idempotent_reserve_capture(self):
        self.assertEqual(self.tx("reserve"),"reserved")
        self.assertEqual(self.tx("reserve"),"reserved")
        self.assertEqual(self.balance(),10)
        self.assertEqual(self.tx("reserve","b"*32,500),"insufficient")
        self.assertEqual(self.tx("capture"),"charged")
        self.assertEqual(self.tx("capture"),"charged")
        self.assertEqual(self.balance(),4)
        self.assertEqual(self.tx("release"),"charged")
        self.assertEqual(self.tx("status",uid=8),"conflict")
        self.assertEqual(self.tx("reserve",credits=500),"conflict")
    def test_release_and_zero(self):
        self.assertEqual(self.tx("reserve"),"reserved")
        self.assertEqual(self.tx("release"),"released")
        self.assertEqual(self.tx("release"),"released")
        self.assertEqual(self.tx("capture"),"released")
        self.assertEqual(self.balance(),10)
        self.assertEqual(self.tx("reserve","b"*32,0),"entitlement_conflict")
        self.assertEqual(self.tx("reserve","b"*32,0,unlimited=True),"reserved")
        self.assertEqual(self.tx("capture","b"*32,0),"charged")
        self.assertEqual(self.balance(),10)
    def test_concurrent_reservations(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            result=list(pool.map(lambda job:self.tx("reserve",job),["a"*32,"b"*32]))
        self.assertEqual(sorted(result),["insufficient","reserved"])
        self.assertEqual(self.balance(),10)
    def test_existing_legacy_hold(self):
        with sqlite3.connect(self.path) as db:
            db.execute("INSERT INTO credit_ledger VALUES('old',7,'video','kling',1,5,500,'reserved','{}',0,0)")
        self.assertEqual(self.tx("reserve"),"insufficient")
    def test_direct_debit_respects_reservation(self):
        self.assertEqual(self.tx("reserve"),"reserved")
        self.assertFalse(debit_available(self.path,7,5))
        self.assertEqual(self.balance(),10)
        self.assertTrue(debit_available(self.path,7,4))
        self.assertEqual(self.balance(),6)
        self.assertEqual(self.tx("capture"),"charged")
        self.assertEqual(self.balance(),0)
    def test_legacy_debit_during_hold(self):
        self.assertEqual(self.tx("reserve"),"reserved")
        with sqlite3.connect(self.path) as db:
            db.execute("UPDATE wallet SET usd=3 WHERE user_id=7")
        self.assertEqual(self.tx("capture"),"insufficient_at_capture")
        self.assertEqual(self.tx("status"),"reserved")
        self.assertEqual(self.balance(),3)

if __name__=="__main__":
    unittest.main()
