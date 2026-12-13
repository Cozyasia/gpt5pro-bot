import hashlib
import hmac
import json
import unittest
from unittest.mock import patch
from app.services.payment_reconciliation import compare, receipt_digest

class PaymentReconciliationTests(unittest.TestCase):
    def setUp(self):
        self.token = "test-only"
        self.rows = [("yookassa", "a", 7, 1000, 99000, "RUB")]
        self.snapshot = {"ok": True, "version": 1,
            "outbox": {"delivered": 1, "paid_pending_delivery": 0, "awaiting_payment": 0, "failed": 0, "other": 0},
            "overlap_processed": 0, "paid_reservations": 0,
            "delivered_digest": receipt_digest(self.token, self.rows)}
    def check(self, rows=None, invalid=0, holds=0):
        return compare(self.snapshot, self.rows if rows is None else rows, self.token,
                       invalid_ledger=invalid, web_paid_reservations=holds)
    def test_digest_matches_bot_protocol(self):
        key = hmac.new(self.token.encode(), b"neyronix-payment-reconcile-v1", hashlib.sha256).digest()
        entry = hmac.new(key, b'["yookassa","a",7,1000,99000,"RUB"]', hashlib.sha256).hexdigest()
        self.assertEqual(receipt_digest(self.token, self.rows), hashlib.sha256(entry.encode()).hexdigest())
    def test_clean_does_not_enable_paid_generation(self):
        result = self.check()
        self.assertTrue(result["payment_reconciliation_clear"])
        self.assertFalse(result["paid_cutover_ready"])
        self.assertTrue(result["read_only"])
    def test_changed_terms_or_missing_receipt_block(self):
        self.assertFalse(self.check(rows=[("yookassa", "a", 7, 1000, 99001, "RUB")])["payment_reconciliation_clear"])
        self.assertFalse(self.check(rows=[])["payment_reconciliation_clear"])
    def test_unsettled_outbox_duplicate_and_holds_block(self):
        for key in ("paid_pending_delivery", "awaiting_payment", "failed", "other"):
            self.snapshot["outbox"][key] = 1
            self.assertFalse(self.check()["payment_reconciliation_clear"])
            self.snapshot["outbox"][key] = 0
        self.snapshot["overlap_processed"] = 1
        self.assertFalse(self.check()["payment_reconciliation_clear"])
        self.snapshot["overlap_processed"] = 0
        self.assertFalse(self.check(invalid=1)["payment_reconciliation_clear"])
        self.assertFalse(self.check(holds=1)["payment_reconciliation_clear"])
        self.snapshot["paid_reservations"] = 1
        self.assertFalse(self.check()["payment_reconciliation_clear"])
    def test_invalid_remote_snapshot_fails_closed(self):
        self.snapshot["outbox"]["delivered"] = True
        with self.assertRaises(ValueError):
            self.check()

    def test_database_receipt_and_orphan_ledger(self):
        from app.db import Database
        from app.models import AccountIdentity, CreditLedgerEntry, User
        from app.services.billing_bridge import credit_telegram_marketplace_payment
        from app.services.payment_reconciliation import audit
        db = Database("sqlite:///:memory:")
        try:
            db.create_all()
            with db.session() as session:
                user = User()
                session.add(user)
                session.flush()
                uid = user.id
                session.add(AccountIdentity(user_id=uid, provider="telegram", subject="7"))
            result = credit_telegram_marketplace_payment(db, telegram_user_id=7,
                provider="yookassa", payment_id="a", credits=1000, amount_minor=99000, currency="RUB")
            self.assertEqual(result["balance"], 1000)
            with patch("app.services.payment_reconciliation.fetch_snapshot", return_value=self.snapshot):
                self.assertTrue(audit(db, self.token)["payment_reconciliation_clear"])
                with db.session() as session:
                    session.add(CreditLedgerEntry(user_id=uid, kind="topup", amount=1000,
                        reference_key="marketplace-payment:yookassa:orphan"))
                self.assertFalse(audit(db, self.token)["checks"]["web_ledger_matches"])
            with db.session() as session:
                self.assertEqual(session.query(CreditLedgerEntry).count(), 2)
        finally:
            db.dispose()
