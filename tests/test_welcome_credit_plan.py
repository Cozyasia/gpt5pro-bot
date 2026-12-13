import unittest
from app.db import Database
from app.models import User, AccountIdentity
from app.services.credits import CreditService
from app.services.welcome_credit_plan import plan

class WelcomeCreditPlanTests(unittest.TestCase):
    def setUp(self):
        self.db=Database("sqlite:///:memory:")
        self.db.create_all()
        self.addCleanup(self.db.dispose)
        with self.db.session() as s:
            s.add(User(id=1))
            s.flush()
            s.add(AccountIdentity(user_id=1,provider="telegram",subject="1001"))
        self.wallet=CreditService(self.db)
        self.wallet.ensure_welcome(1)
    def test_exact_unspent_grant(self):
        self.assertEqual(plan(self.db)["eligible_remaining_welcome_credits"],100)
        self.assertEqual(self.wallet.balance(1),100)
    def test_consumed_credits_are_not_migrated(self):
        hold=self.wallet.reserve(1,"task-1",25)
        self.wallet.capture(hold.id)
        result=plan(self.db)
        self.assertEqual(result["eligible_remaining_welcome_credits"],75)
        self.assertEqual(result["blocked_accounts"],0)
        self.assertFalse(result["paid_cutover_ready"])
    def test_paid_topup_blocks(self):
        self.wallet.add_credits(1,100,"test:paid")
        self.assertEqual(plan(self.db)["blocked_accounts"],1)
        self.assertEqual(plan(self.db)["eligible_remaining_welcome_credits"],0)
        self.assertEqual(self.wallet.balance(1),200)
    def test_active_hold_blocks(self):
        self.wallet.reserve(1,"task-2",25)
        self.assertEqual(plan(self.db)["blocked_accounts"],1)
        self.assertEqual(self.wallet.balance(1),75)
