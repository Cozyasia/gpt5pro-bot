import json
import tempfile
import time
import unittest
import sqlite3
from pathlib import Path
from tornado.testing import AsyncHTTPTestCase
from tornado.web import Application
from neyrobot_prod.web_entitlements import make_handler as entitlement_handler, bridge_mac
from neyrobot_prod.web_wallet_transactions import make_handler as wallet_handler
from neyrobot_prod.web_live_search import make_handler as search_handler
from neyrobot_prod.web_pilot_access import SUPPORT_TEST_IDS

class PilotAccessTests(AsyncHTTPTestCase):
    def get_app(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=Path(self.tmp.name)/"test.db"
        with sqlite3.connect(self.path) as db:
            db.executescript("CREATE TABLE wallet(user_id INTEGER PRIMARY KEY,usd REAL); CREATE TABLE credit_ledger(tx_id TEXT PRIMARY KEY,user_id INTEGER,feature TEXT,engine TEXT,provider_cost_usd REAL,retail_usd REAL,credits REAL,status TEXT,metadata_json TEXT,created_ts INTEGER,updated_ts INTEGER);")
        self.addCleanup(self.tmp.cleanup)
        async def search(query):
            return "[1] Test\nURL: https://example.com/news\nФрагмент: Test"
        unlimited=lambda uid,_:uid==777
        return Application([(r"/entitlement",entitlement_handler("token",unlimited,777)),
            (r"/wallet",wallet_handler("token",self.path,lambda x:x/100,unlimited,777)),
            (r"/search",search_handler("token",unlimited,777,search,lambda:True))])
    def signed(self,path,payload,direction):
        body=json.dumps(payload).encode()
        stamp=str(int(time.time()))
        nonce="a"*32
        headers={"X-Neyronix-Timestamp":stamp,"X-Neyronix-Nonce":nonce,"X-Neyronix-Signature":bridge_mac("token",direction,stamp,nonce,body)}
        return self.fetch(path,method="POST",body=body,headers=headers)
    def test_support_not_admin_and_zero_only(self):
        uid=next(iter(SUPPORT_TEST_IDS))
        result=json.loads(self.signed("/entitlement",{"telegram_user_id":uid},"request").body)
        self.assertTrue(result["unlimited"])
        self.assertTrue(result["pilot"])
        self.assertFalse(result["owner"])
        self.assertFalse(json.loads(self.signed("/entitlement",{"telegram_user_id":uid+1},"request").body)["unlimited"])
        p={"op":"reserve","telegram_user_id":uid,"job":"a"*32,"credits":0}
        self.assertEqual(json.loads(self.signed("/wallet",p,"wallet-tx-request").body)["state"],"reserved")
        self.assertEqual(json.loads(self.signed("/wallet",{**p,"op":"capture"},"wallet-tx-request").body)["state"],"charged")
        self.assertEqual(json.loads(self.signed("/wallet",{**p,"job":"b"*32,"credits":1},"wallet-tx-request").body)["state"],"disabled")
        self.assertEqual(json.loads(self.signed("/wallet",{**p,"job":"c"*32,"telegram_user_id":uid+1},"wallet-tx-request").body)["state"],"disabled")
        self.assertEqual(self.signed("/search",{"telegram_user_id":uid,"query":"test"},"live-search-request").code,200)
        self.assertEqual(self.signed("/search",{"telegram_user_id":uid+1,"query":"test"},"live-search-request").code,403)
