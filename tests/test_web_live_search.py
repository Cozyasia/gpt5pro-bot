import json
import time
import unittest
from tornado.testing import AsyncHTTPTestCase
from tornado.web import Application
from neyrobot_prod.web_live_search import make_handler
from neyrobot_prod.web_entitlements import bridge_mac

class RelayTests(AsyncHTTPTestCase):
    calls=0
    async def search(self,query):
        self.calls+=1
        return "[1] Test\nURL: https://example.com/news\nФрагмент: Test"
    def get_app(self):
        return Application([(r"/",make_handler("test-token",lambda uid,_:uid==777,777,self.search,lambda:True))])
    def request(self,payload,signed=True):
        body=json.dumps(payload).encode()
        stamp=str(int(time.time()))
        nonce="a"*32
        headers={"X-Neyronix-Timestamp":stamp,"X-Neyronix-Nonce":nonce,"X-Neyronix-Signature":bridge_mac("test-token","live-search-request",stamp,nonce,body) if signed else "invalid"}
        response=self.fetch("/",method="POST",body=body,headers=headers)
        if response.code==200:
            self.assertEqual(response.headers["X-Neyronix-Signature"],bridge_mac("test-token","live-search-response",stamp,nonce,response.body))
        return response
    def test_auth_and_owner_scope(self):
        self.assertEqual(self.request({"op":"health"}).code,200)
        self.assertEqual(self.request({"telegram_user_id":777,"query":"Test"},False).code,403)
        self.assertEqual(self.request({"telegram_user_id":778,"query":"Test"}).code,403)
        self.assertEqual(self.calls,0)
        self.assertEqual(self.request({"telegram_user_id":777,"query":"Test"}).code,200)
        self.assertEqual(self.calls,1)
if __name__=="__main__":
    unittest.main()
