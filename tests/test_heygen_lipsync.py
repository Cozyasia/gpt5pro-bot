import asyncio
import unittest

import httpx
from neyrobot_prod.heygen_lipsync import run_heygen_lipsync


class LipsyncTests(unittest.IsolatedAsyncioTestCase):
    async def test_submit_precision_and_resume(self):
        requests = []
        states = []
        def respond(request):
            requests.append(request)
            if request.method == "POST":
                import json
                body = json.loads(request.content)
                self.assertEqual(body["mode"], "precision")
                self.assertFalse(body["enable_dynamic_duration"])
                self.assertEqual(body["video"]["url"], "https://example.test/scene.mp4")
                self.assertEqual(body["audio"]["url"], "https://example.test/voice.mp3")
                self.assertTrue(request.headers["Idempotency-Key"].startswith("neyronix-"))
                return httpx.Response(200, json={"data":{"lipsync_id":"ls_123"}})
            self.assertTrue(request.url.path.endswith("/ls_123"))
            return httpx.Response(200, json={"data":{"status":"completed","video_url":"https://example.test/result.mp4"}})
        kwargs = dict(api_key="test-key", request_key="clip:1", transport=httpx.MockTransport(respond))
        result = await run_heygen_lipsync("https://example.test/scene.mp4", "https://example.test/voice.mp3",
                                          on_task_id=states.append, **kwargs)
        self.assertEqual(result, "https://example.test/result.mp4")
        self.assertEqual(states, ["ls_123"])
        self.assertEqual([r.method for r in requests], ["POST","GET"])
        await run_heygen_lipsync("https://example.test/scene.mp4", "https://example.test/voice.mp3",
                                existing_task_id=states[0], **kwargs)
        self.assertEqual([r.method for r in requests], ["POST","GET","GET"])

    async def test_stable_idempotency_for_same_request(self):
        keys = []
        def respond(request):
            if request.method == "POST":
                keys.append(request.headers["Idempotency-Key"])
                return httpx.Response(200,json={"data":{"lipsync_id":"ls_1"}})
            return httpx.Response(200,json={"data":{"status":"completed","video_url":"https://example.test/out.mp4"}})
        for _ in range(2):
            await run_heygen_lipsync("https://example.test/v", "https://example.test/a",
                                   api_key="x", request_key="same", transport=httpx.MockTransport(respond))
        self.assertEqual(keys[0], keys[1])

    async def test_error_and_invalid_input(self):
        def fail(request):
            return httpx.Response(402,json={"error":{"code":"insufficient_credit","message":"secret detail"}})
        with self.assertRaisesRegex(RuntimeError, "402 insufficient_credit"):
            await run_heygen_lipsync("https://example.test/v", "https://example.test/a",
                                    api_key="x", request_key="k", transport=httpx.MockTransport(fail))
        with self.assertRaises(ValueError):
            await run_heygen_lipsync("http://example.test/v", "https://example.test/a",
                                    api_key="x", request_key="k", transport=httpx.MockTransport(fail))

    async def test_provider_failure_never_resubmits(self):
        calls = []
        def fail(request):
            calls.append(request.method)
            return httpx.Response(200,json={"data":{"status":"failed","failure_code":"face_not_found"}})
        with self.assertRaisesRegex(RuntimeError, "face_not_found"):
            await run_heygen_lipsync("https://example.test/v", "https://example.test/a",
                                    api_key="x", request_key="k", existing_task_id="ls_1",
                                    transport=httpx.MockTransport(fail))
        self.assertEqual(calls, ["GET"])


if __name__ == "__main__":
    unittest.main()
