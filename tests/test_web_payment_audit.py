import tempfile
import sqlite3
import unittest
from pathlib import Path
from neyrobot_prod.web_payment_audit import inspect_payments,receipt_digest
class AuditTest(unittest.TestCase):
    def test_read_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"test.db"
            with sqlite3.connect(p) as s:
                s.executescript("CREATE TABLE marketplace_topup_outbox(provider,payment_id,user_id,credits,amount_rub,status);CREATE TABLE payment_events(provider,payment_id,provider_charge_id,kind,status);CREATE TABLE credit_ledger(status,retail_usd);INSERT INTO marketplace_topup_outbox VALUES('yookassa','a',7,1000,990,'delivered'),('yookassa','b',8,3000,2790,'paid_pending_delivery');INSERT INTO payment_events VALUES('yookassa','a',NULL,'credit_topup','processed');INSERT INTO credit_ledger VALUES('reserved',2);")
            before=p.read_bytes()
            r=inspect_payments(p,"test")
            self.assertEqual(r["outbox"]["delivered"],1)
            self.assertEqual(r["outbox"]["paid_pending_delivery"],1)
            self.assertEqual(r["overlap_processed"],1)
            self.assertEqual(r["paid_reservations"],1)
            self.assertEqual(r["delivered_digest"],receipt_digest("test",[("yookassa","a",7,1000,99000,"RUB")]))
            self.assertEqual(p.read_bytes(),before)
