import os
import unittest
from unittest.mock import patch
from app.db import Database
from app.models import User, AccountIdentity, WelcomeMigration
from app.services.credits import CreditService, InsufficientCredits
from app.services.shared_wallet import WalletUnavailable
from app.services.welcome_migration import migrate

class WelcomeMigrationTests(unittest.TestCase):
    def setUp(self):
        self.db=Database("sqlite:///:memory:")
        self.db.create_all()
        self.addCleanup(self.db.dispose)
        with self.db.session() as s:
            s.add(User(id=1))
            s.flush()
            s.add(AccountIdentity(user_id=1,provider="telegram",subject="42"))
        self.wallet=CreditService(self.db)
        self.wallet.ensure_welcome(1)
        self.remote={}
        self.imports=0
        self.lose_response=False
        self.env=patch.dict(os.environ,{"WEB_WELCOME_MIGRATION_ENABLED":"1"})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.owner=patch("app.services.welcome_migration.has_owner_unlimited",return_value=True)
        self.owner.start()
        self.addCleanup(self.owner.stop)
        self.rpc=patch("app.services.welcome_migration.call_transaction",side_effect=self.call)
        self.rpc.start()
        self.addCleanup(self.rpc.stop)
    def call(self,token,p):
        if p["op"]=="health":
            return {"welcome_import_supported":True,"welcome_import_enabled":True}
        job=p["job"]
        if p["op"]=="welcome-status":
            return {"state":"imported" if job in self.remote else "missing"}
        if job not in self.remote:
            self.remote[job]=p["credits"]
            self.imports+=1
        if self.lose_response:
            self.lose_response=False
            raise WalletUnavailable("lost response")
        return {"state":"imported"}
    def test_exactly_once(self):
        self.assertEqual(migrate(self.db,1,"token")["credits"],100)
        self.assertEqual(migrate(self.db,1,"token")["credits"],100)
        self.assertEqual(self.wallet.balance(1),0)
        self.assertEqual(self.imports,1)
    def test_ambiguous_response_and_resume(self):
        self.lose_response=True
        with self.assertRaises(WalletUnavailable):
            migrate(self.db,1,"token")
        self.assertEqual(self.wallet.balance(1),0)
        with self.db.session() as s:
            self.assertEqual(s.get(WelcomeMigration,1).state,"pending")
        with self.assertRaises(InsufficientCredits):
            self.wallet.reserve(1,"other-task",1)
        self.assertEqual(migrate(self.db,1,"token")["state"],"imported")
        self.assertEqual(self.imports,1)
    def test_active_hold_blocks(self):
        self.wallet.reserve(1,"held",1)
        with self.assertRaises(WalletUnavailable):
            migrate(self.db,1,"token")
        self.assertEqual(self.imports,0)
        self.assertEqual(self.wallet.balance(1),99)
    def test_disabled_no_mutation(self):
        with patch.dict(os.environ,{"WEB_WELCOME_MIGRATION_ENABLED":"0"}):
            with self.assertRaises(WalletUnavailable):
                migrate(self.db,1,"token")
        self.assertEqual(self.wallet.balance(1),100)
