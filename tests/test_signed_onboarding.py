import json
import os
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from tornado.testing import AsyncHTTPTestCase
from tornado.web import Application
from neyrobot_prod.web_entitlements import bridge_mac
from neyrobot_prod.web_wallet_transactions import make_handler

class SignedOnboardingTests(AsyncHTTPTestCase):
    def get_app(self):
        self.temp=tempfile.TemporaryDirectory()
        self.path=Path(self.temp.name)/"wallet.db"
        with sqlite3.connect(self.path) as db:
            db.execute("CREATE TABLE wallet(user_id INTEGER PRIMARY KEY,usd REAL DEFAULT 0)")
        return Application([("/wallet",make_handler("test-token",self.path,lambda n:n/100,lambda *a:False,7))])
    def tearDown(self):
        super().tearDown()
        self.temp.cleanup()
    def call(self,op,uid=8,credits=100,job="a"*32,signed=True):
        body=json.dumps({"op":op,"telegram_user_id":uid,"job":job,"credits":credits}).encode()
        stamp=str(int(time.time()))
        nonce="c"*32
        sig=bridge_mac("test-token","wallet-tx-request",stamp,nonce,body) if signed else "invalid"
        response=self.fetch("/wallet",method="POST",body=body,headers={"X-Neyronix-Timestamp":stamp,"X-Neyronix-Nonce":nonce,"X-Neyronix-Signature":sig})
        if response.code==200:
            self.assertEqual(response.headers["X-Neyronix-Signature"],bridge_mac("test-token","wallet-tx-response",stamp,nonce,response.body))
            return json.loads(response.body)["state"]
        return response.code
    def test_signed_once_and_disabled_gate(self):
        with patch.dict(os.environ,{"WEB_SHARED_WALLET_WRITE_ENABLED":"0"}):
            self.assertEqual(self.call("welcome-onboarding-import"),"disabled")
            self.assertEqual(self.call("welcome-onboarding-import",signed=False),403)
        with patch.dict(os.environ,{"WEB_SHARED_WALLET_WRITE_ENABLED":"1"}):
            self.assertEqual(self.call("welcome-onboarding-import",credits=99),503)
            self.assertEqual(self.call("welcome-onboarding-import"),"imported")
            self.assertEqual(self.call("welcome-onboarding-import"),"imported")
            self.assertEqual(self.call("welcome-onboarding-import",job="b"*32),"conflict")
        with patch.dict(os.environ,{"WEB_SHARED_WALLET_WRITE_ENABLED":"0"}):
            self.assertEqual(self.call("welcome-onboarding-status"),"imported")
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute("SELECT usd FROM wallet WHERE user_id=8").fetchone()[0],1)
