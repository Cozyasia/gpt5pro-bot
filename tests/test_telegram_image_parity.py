import base64
import io
import unittest
from unittest.mock import Mock
from types import SimpleNamespace
from PIL import Image
from neyrobot_prod.image_parity import direct_image, decode_image, _nano_result, MODEL

class TelegramImageParityTests(unittest.TestCase):
    def setUp(self):
        buf=io.BytesIO()
        Image.new("RGB",(32,32),"blue").save(buf,format="PNG")
        self.raw=buf.getvalue()
        self.encoded=base64.b64encode(self.raw).decode()
        self.client=Mock()
        self.client.base_url="https://api.openai.com/v1/"
        self.client.with_options.return_value=self.client
        self.client.images.generate.return_value=SimpleNamespace(data=[SimpleNamespace(b64_json=self.encoded)])
    def test_exact_single_request(self):
        self.assertEqual(direct_image(self.client,"Bottle"),self.raw)
        self.client.with_options.assert_called_once_with(max_retries=0)
        self.client.images.generate.assert_called_once_with(model=MODEL,prompt="Bottle",size="1024x1024",n=1,extra_body={"quality":"medium","output_format":"png","complexity":"low"})
    def test_no_retry_after_error(self):
        self.client.images.generate.side_effect=RuntimeError("timeout")
        with self.assertRaises(RuntimeError):
            direct_image(self.client,"Bottle")
        self.assertEqual(self.client.images.generate.call_count,1)
    def test_custom_endpoint_blocked(self):
        self.client.base_url="https://example.com/v1"
        with self.assertRaises(ValueError):
            direct_image(self.client,"Bottle")
        self.client.images.generate.assert_not_called()
    def test_nano_and_invalid_payload(self):
        self.assertEqual(_nano_result({"candidates":[{"content":{"parts":[{"thought":True,"inlineData":{"data":"ignore"}},{"inlineData":{"data":self.encoded}}]}}]}),self.raw)
        with self.assertRaises(Exception):
            decode_image(base64.b64encode(b"not an image").decode())


    def test_exact_nano_request_and_no_retries(self):
        from unittest.mock import patch
        from neyrobot_prod.image_parity import nano_image,NANO
        response=Mock()
        response.json.return_value={"candidates":[{"content":{"parts":[{"inlineData":{"data":self.encoded}}]}}]}
        with patch("httpx.Client") as factory:
            client=factory.return_value.__enter__.return_value
            client.post.return_value=response
            self.assertEqual(nano_image("key","https://api.cometapi.com","test",self.encoded,"image/png"),self.raw)
            self.assertEqual(client.post.call_count,1)
            self.assertEqual(client.post.call_args.args[0],"https://api.cometapi.com/v1beta/models/"+NANO+":generateContent")
            client.post.reset_mock()
            client.post.side_effect=RuntimeError("ambiguous response")
            with self.assertRaises(RuntimeError):
                nano_image("key","https://api.cometapi.com","test",self.encoded,"image/png")
            self.assertEqual(client.post.call_count,1)
