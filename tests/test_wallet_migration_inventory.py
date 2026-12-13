import unittest
from app.db import Database
from app.models import User, AccountIdentity
from app.services.credits import CreditService
from app.services.wallet_migration_inventory import inventory

class MigrationInventoryTests(unittest.TestCase):
    def setUp(self):
        self.db=Database("sqlite:///:memory:")
        self.db.create_all()
        self.addCleanup(self.db.dispose)
        with self.db.session() as s:
            s.add_all([User(id=1),User(id=2)])
            s.flush()
            s.add(AccountIdentity(user_id=1,provider="telegram",subject="1001"))
    def test_empty_inventory(self):
        result=inventory(self.db)
        self.assertTrue(result["local_inventory_clear"])
        self.assertFalse(result["paid_cutover_ready"])
    def test_positive_balance_requires_reconciliation(self):
        wallet=CreditService(self.db)
        wallet.add_credits(1,100,"welcome:1")
        wallet.add_credits(2,200,"test:topup")
        result=inventory(self.db)
        self.assertEqual(result["counts"]["positive_local_accounts"],2)
        self.assertEqual(result["counts"]["positive_unlinked_accounts"],1)
        self.assertFalse(result["checks"]["all_positive_balances_linked"])
        self.assertFalse(result["checks"]["no_unclassified_positive_local_balances"])
        self.assertEqual(wallet.balance(1),100)
        self.assertEqual(wallet.balance(2),200)
    def test_paid_hold_blocks_migration(self):
        wallet=CreditService(self.db)
        wallet.add_credits(1,100,"test:topup")
        wallet.reserve(1,"test-task",20)
        result=inventory(self.db)
        self.assertFalse(result["checks"]["no_active_paid_local_holds"])
        self.assertFalse(result["paid_cutover_ready"])
        self.assertEqual(wallet.balance(1),80)
