import json
import time
import unittest
from types import SimpleNamespace
from tornado.testing import AsyncHTTPTestCase
from tornado.web import Application
from neyrobot_prod.web_entitlements import bridge_mac
from neyrobot_prod.web_pricing import make_handler

class PricingRelayTests(AsyncHTTPTestCase):
    def get_app(self):
        runtime={"_retail_credits":lambda x:int(x*300),
                 "SUNO_COST_USD":.5,"IMG_COST_USD":.1,
                 "_video_provider_cost_usd":lambda engine,seconds,model: seconds*.1,
                 "NEYRONIX_USD_CREDITS_ENABLED":True}
        catalog=lambda:[SimpleNamespace(credits=c,rub=r) for c,r in [(1000,990),(3000,2790),(7000,6290)]]
        return Application([(r"/",make_handler("test-token",runtime,catalog))])
    def test_signed_snapshot(self):
        body=b'{"op":"snapshot"}'
        stamp=str(int(time.time()))
        nonce="a"*32
        headers={"X-Neyronix-Timestamp":stamp,"X-Neyronix-Nonce":nonce,"X-Neyronix-Signature":bridge_mac("test-token","pricing-request",stamp,nonce,body)}
        response=self.fetch("/",method="POST",body=body,headers=headers)
        self.assertEqual(response.code,200)
        self.assertEqual(response.headers["X-Neyronix-Signature"],bridge_mac("test-token","pricing-response",stamp,nonce,response.body))
        result=json.loads(response.body)
        self.assertEqual(result["retail_references"]["suno"],150)
        self.assertEqual(result["retail_references"]["seedance:default:8"],240)
        self.assertIsNone(result["retail_references"]["selfie"])
        self.assertNotIn("provider_cost",response.body.decode())
        self.assertEqual(self.fetch("/",method="POST",body=body).code,403)
