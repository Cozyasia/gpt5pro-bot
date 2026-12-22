import os
import unittest
from unittest.mock import patch

import httpx

os.environ.setdefault("BOT_TOKEN", "123456:test-token")
os.environ.setdefault("PUBLIC_URL", "https://test.onrender.com")
os.environ.setdefault("OPENAI_API_KEY", "sk-test")
import main
from neyrobot_prod.provider_errors import ProviderCreateUncertain, CREATE_READ_TIMEOUT_S


class CreateUncertainTests(unittest.IsolatedAsyncioTestCase):
    async def test_timeout_on_create_is_uncertain_and_sent_once(self):
        calls = []

        async def fake_post(self, url, **kwargs):
            calls.append(kwargs.get("timeout"))
            raise httpx.ReadTimeout("")

        with patch.object(httpx.AsyncClient, "post", new=fake_post):
            with self.assertRaises(ProviderCreateUncertain) as ctx:
                await main._create_and_poll_i2v_bytes(
                    "https://comet.test", "key", [("/kling/v1/videos/image2video", {"a": 1})],
                    ["/x/{id}"], "Kling 3.0 vocal scene 2",
                )
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0].read, CREATE_READ_TIMEOUT_S)
        self.assertIn("дважды", str(ctx.exception))

    async def test_http_error_still_plain_runtime_error(self):
        async def fake_post(self, url, **kwargs):
            return httpx.Response(403, json={"code": "insufficient_user_quota"}, request=httpx.Request("POST", url))

        with patch.object(httpx.AsyncClient, "post", new=fake_post):
            with self.assertRaises(RuntimeError) as ctx:
                await main._create_and_poll_i2v_bytes(
                    "https://comet.test", "key", [("/p", {})], ["/x/{id}"], "scene",
                )
        self.assertNotIsInstance(ctx.exception, ProviderCreateUncertain)
        self.assertIn("403", str(ctx.exception))

    def test_avatar_fallback_never_replaces_uncertain_create(self):
        source = open(main.__file__, encoding="utf-8").read()
        block = source[source.index("except Exception as avatar_exc:"):][:900]
        self.assertIn('"ProviderCreateUncertain"', block)


if __name__ == "__main__":
    unittest.main()
