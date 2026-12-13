import json
import unittest
from unittest.mock import patch
import httpx
from app.services import shared_wallet as wallet

class SharedWalletClient(unittest.TestCase):
    def test_stable_transaction_key(self):
        calls=[]
        def fake(token,payload):
            calls.append(payload)
            return {"ok":True,"state":"reserved"}
        with patch.object(wallet,"telegram_identity",return_value=123),patch.object(wallet,"call_transaction",side_effect=fake):
            task="12345678-1234-1234-1234-123456789012"
            wallet.transaction(None,1,"token","reserve",task,20)
            wallet.transaction(None,1,"token","status",task,20)
            wallet.transaction(None,1,"token","reserve",task,20,attempt=1)
        self.assertEqual(calls[0]["job"],calls[1]["job"])
        self.assertNotEqual(calls[0]["job"],calls[2]["job"])
        self.assertEqual(calls[0]["telegram_user_id"],123)
    def test_transport_timeout_is_unknown(self):
        with patch.object(wallet.httpx,"post",side_effect=httpx.ReadTimeout("timeout")):
            with self.assertRaises(wallet.WalletUnavailable):
                wallet.call_transaction("test-token",{"op":"health"})
    def test_signature_verified(self):
        def fake(url,**kwargs):
            headers=kwargs["headers"]
            data=json.dumps({"ok":True,"state":"reserved"}).encode()
            signature=wallet.bridge_mac("token","wallet-tx-response",headers["X-Neyronix-Timestamp"],headers["X-Neyronix-Nonce"],data)
            return httpx.Response(200,content=data,headers={"X-Neyronix-Signature":signature},request=httpx.Request("POST",url))
        with patch.object(wallet.httpx,"post",side_effect=fake):
            self.assertEqual(wallet.call_transaction("token",{"op":"health"})["state"],"reserved")
        with patch.object(wallet.httpx,"post",return_value=httpx.Response(200,json={"ok":True},request=httpx.Request("POST",wallet.URL))):
            with self.assertRaises(wallet.WalletUnavailable):
                wallet.call_transaction("token",{"op":"health"})

if __name__=="__main__":
    unittest.main()
