import sqlite3
import tempfile
import unittest
from pathlib import Path
from neyrobot_prod.web_wallet_audit import audit

class WalletAudit(unittest.TestCase):
    def test_available_and_reserved_without_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"wallet.db"
            with sqlite3.connect(path) as db:
                db.executescript("CREATE TABLE wallet(user_id INTEGER PRIMARY KEY,usd REAL); CREATE TABLE credit_ledger(user_id INTEGER, retail_usd REAL,status TEXT); INSERT INTO wallet VALUES(7,10.25),(8,1); INSERT INTO credit_ledger VALUES(7,2.5,'reserved'),(7,3,'charged'),(8,1,'reserved');")
            before=path.read_bytes()
            self.assertEqual(audit(path,7,lambda x:x*100)["credits"],775)
            self.assertEqual(audit(path,7,lambda x:x*100)["reserved_credits"],250)
            self.assertEqual(audit(path,8,lambda x:x*100)["credits"],0)
            self.assertEqual(audit(path,9,lambda x:x*100)["credits"],0)
            self.assertEqual(path.read_bytes(),before)
            self.assertRaises(ValueError,audit,path,7,lambda x:0)

if __name__=="__main__":
    unittest.main()
