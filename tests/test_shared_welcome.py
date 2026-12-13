import os
import unittest
from unittest.mock import patch
from app.db import Database
from app.models import WelcomeMigration
from app.services.auth import upsert_telegram_user,TelegramIdentity
from app.services.credits import CreditService
from app.services.shared_welcome import ensure_onboarding
from app.services.shared_wallet import WalletUnavailable

class SharedWelcomeTests(unittest.TestCase):
    def setUp(self):
        self.db=Database("sqlite:///:memory:")
        self.db.create_all()
        self.addCleanup(self.db.dispose)
        self.env=patch.dict(os.environ,{"WEB_SHARED_WALLET_WRITE_ENABLED":"1"})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.identity=TelegramIdentity(42,"test",None)
        self.receipts={}
        self.lost=False
        self.imports=0
        self.rpc=patch("app.services.shared_welcome.call_transaction",side_effect=self.call)
        self.rpc.start()
        self.addCleanup(self.rpc.stop)
    def call(self,token,p):
        if p["op"]=="health":
            return {"welcome_onboarding_supported":True,"writes_enabled":True}
        if p["op"]=="welcome-onboarding-status":
            return {"state":"imported" if p["job"] in self.receipts else "missing"}
        if p["job"] not in self.receipts:
            self.receipts[p["job"]]=100
            self.imports+=1
        if self.lost:
            self.lost=False
            raise WalletUnavailable("lost response")
        return {"state":"imported"}
    def test_registration_retry_and_no_local_grant(self):
        uid=upsert_telegram_user(self.db,self.identity).id
        self.assertEqual(upsert_telegram_user(self.db,self.identity).id,uid)
        self.assertEqual(CreditService(self.db).balance(uid),0)
        self.lost=True
        with self.assertRaises(WalletUnavailable): ensure_onboarding(self.db,uid,"token")
        self.assertTrue(ensure_onboarding(self.db,uid,"token"))
        self.assertTrue(ensure_onboarding(self.db,uid,"token"))
        self.assertEqual(self.imports,1)
        self.assertEqual(CreditService(self.db).balance(uid),0)
        with self.db.session() as s:
            self.assertEqual(s.get(WelcomeMigration,uid).state,"imported")
    def test_disabled_gate_keeps_pending_and_does_not_import(self):
        uid=upsert_telegram_user(self.db,self.identity).id
        with patch.dict(os.environ,{"WEB_SHARED_WALLET_WRITE_ENABLED":"0"}):
            with self.assertRaises(WalletUnavailable): ensure_onboarding(self.db,uid,"token")
            self.assertEqual(upsert_telegram_user(self.db,self.identity).id,uid)
            CreditService(self.db).ensure_welcome(uid)
        self.assertEqual(self.imports,0)
        self.assertEqual(CreditService(self.db).balance(uid),0)
    def test_legacy_registration_unchanged(self):
        with patch.dict(os.environ,{"WEB_SHARED_WALLET_WRITE_ENABLED":"0"}):
            uid=upsert_telegram_user(self.db,self.identity).id
            self.assertFalse(ensure_onboarding(self.db,uid,"token"))
        self.assertEqual(CreditService(self.db).balance(uid),100)
    def test_no_implicit_local_grant_in_shared_mode(self):
        from app.models import User
        with self.db.session() as s:
            u=User()
            s.add(u)
            s.flush()
            uid=u.id
        CreditService(self.db).ensure_welcome(uid)
        self.assertEqual(CreditService(self.db).balance(uid),0)
