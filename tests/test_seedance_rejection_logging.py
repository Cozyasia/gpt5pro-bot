import asyncio
import unittest
from unittest.mock import patch

import httpx

import video_studio

KEY = "sk-test-secret-key"
PROMPT = "private user prompt"


def _handler(request):
    return httpx.Response(503, json={"code": "model_not_found", "message": f"no available channel for {KEY}"})


class SeedanceRejectionLoggingTest(unittest.TestCase):
    def test_each_rejected_model_is_logged_without_secrets(self):
        transport = httpx.MockTransport(_handler)
        real_client = httpx.AsyncClient
        with patch.object(video_studio.httpx, "AsyncClient", lambda **kw: real_client(transport=transport)):
            with self.assertLogs("gpt-bot", level="WARNING") as logs:
                with self.assertRaises(video_studio.SeedanceError):
                    asyncio.run(video_studio.seedance_generate(
                        api_key=KEY, base_url="https://api.cometapi.com", prompt=PROMPT, seconds=8, aspect="9:16",
                        model="seedance-2-5", model_fallbacks=["seedance-2-5-260628"],
                        reference_bytes=b"jpegbytes", reference_name="a.jpg",
                    ))
        text = "\n".join(logs.output)
        self.assertIn("model=seedance-2-5 status=503 code=model_not_found seconds=8 size=720x1280", text)
        self.assertIn("model=seedance-2-5-260628", text)
        self.assertIn("[redacted]", text)
        self.assertNotIn(KEY, text)
        self.assertNotIn(PROMPT, text)


if __name__ == "__main__":
    unittest.main()
