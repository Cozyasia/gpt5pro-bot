import base64
import unittest
from unittest.mock import patch

import httpx
import video_studio


class RoutingTests(unittest.IsolatedAsyncioTestCase):
    async def run_request(self, handler, on_task_id=None):
        client = httpx.AsyncClient
        transport = httpx.MockTransport(handler)
        with patch.object(video_studio.httpx, "AsyncClient",
                          side_effect=lambda **kw: client(transport=transport, **kw)):
            return await video_studio.seedance_generate(
                api_key="test-key", base_url="https://example.test",
                prompt="scene", seconds=10, model="primary",
                model_fallbacks=["alias"], on_task_id=on_task_id,
                poll_interval_s=0,
            )

    async def test_explicit_model_unavailable_uses_configured_alias(self):
        calls = []

        def handler(request):
            if request.method == "POST":
                body = request.content.decode()
                calls.append(body)
                if len(calls) == 1:
                    return httpx.Response(503, json={"error": {
                        "code": "model_not_found",
                        "message": "The requested model is temporarily unavailable.",
                    }})
                return httpx.Response(200, json={"task_id": "task-1"})
            return httpx.Response(200, json={
                "status": "completed", "video_base64": base64.b64encode(b"video").decode(),
            })

        self.assertEqual(await self.run_request(handler), b"video")
        self.assertEqual(len(calls), 2)
        self.assertIn("primary", calls[0])
        self.assertIn("alias", calls[1])

    async def test_ambiguous_gateway_error_never_resubmits(self):
        calls = []

        def handler(request):
            calls.append(request.method)
            return httpx.Response(503, json={"error": {"message": "gateway timeout"}})

        with self.assertRaises(video_studio.SeedanceError):
            await self.run_request(handler)
        self.assertEqual(calls, ["POST"])

    async def test_task_id_in_error_resumes_without_resubmitting(self):
        calls, task_ids = [], []

        def handler(request):
            calls.append(request.method)
            if request.method == "POST":
                return httpx.Response(503, json={"error": {"task_id": "task-2"}})
            return httpx.Response(200, json={
                "status": "completed", "video_base64": base64.b64encode(b"video").decode(),
            })

        self.assertEqual(await self.run_request(handler, task_ids.append), b"video")
        self.assertEqual(calls, ["POST", "GET"])
        self.assertEqual(task_ids, ["task-2"])
