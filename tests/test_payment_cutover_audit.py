import unittest
from app.services.payment_cutover_audit import reconcile,receipt_digest
class AuditTest(unittest.TestCase):
    def test_reconcile(self):
        rows=[("yookassa","a",7,1000,99000,"RUB")]
        digest=receipt_digest("test",rows)
        web={"receipt_count":1,"receipt_digest":digest,"receipt_mismatches":0,"positive_balances":1,"negative_balances":0,"positive_unlinked_balances":0,"paid_reservations":0,"unsettled_shared_wallet":0}
        bot={"outbox":{"delivered":1,"awaiting_payment":0,"paid_pending_delivery":0,"other":0},"delivered_digest":digest,"overlap_processed":0,"paid_reservations":0}
        r=reconcile(web,bot)
        self.assertTrue(r["receipts_match"])
        self.assertIn("legacy_web_balance_requires_migration",r["blockers"])
        self.assertFalse(r["paid_cutover_ready"])
        self.assertNotIn(digest,str(r))
        self.assertIn("receipt_mismatch",reconcile(web,{**bot,"delivered_digest":receipt_digest("test",[("yookassa","a",8,1000,99000,"RUB")])})["blockers"])
        self.assertIn("possible_double_credit",reconcile(web,{**bot,"overlap_processed":1})["blockers"])
        self.assertIn("pending_payment",reconcile(web,{**bot,"outbox":{**bot["outbox"],"paid_pending_delivery":1}})["blockers"])


    def test_real_web_ledger(self):
        from app.db import Database
        from app.models import User,AccountIdentity,CreditLedgerEntry
        from app.services.billing_bridge import credit_telegram_marketplace_payment
        from app.services.payment_cutover_audit import inspect_web
        db=Database("sqlite:///:memory:")
        try:
            db.create_all()
            with db.session() as s:
                user=User()
                s.add(user)
                s.flush()
                uid=user.id
                s.add(AccountIdentity(user_id=uid,provider="telegram",subject="7"))
                s.add(CreditLedgerEntry(user_id=uid,kind="welcome",amount=100,reference_key="test:welcome"))
            credit_telegram_marketplace_payment(db,telegram_user_id=7,provider="yookassa",payment_id="a",credits=1000,amount_minor=99000,currency="RUB")
            r=inspect_web(db,"test")
            self.assertEqual(r["receipt_count"],1)
            self.assertEqual(r["receipt_mismatches"],0)
            self.assertEqual(r["positive_balance_credits"],1100)
            self.assertEqual(r["receipt_digest"],receipt_digest("test",[("yookassa","a",7,1000,99000,"RUB")]))
            self.assertEqual(inspect_web(db,"test"),r)
            with db.session() as s:
                s.add(CreditLedgerEntry(user_id=uid,kind="topup",amount=1000,reference_key="marketplace-payment:yookassa:orphan"))
            self.assertEqual(inspect_web(db,"test")["receipt_mismatches"],1)
        finally:
            db.dispose()
