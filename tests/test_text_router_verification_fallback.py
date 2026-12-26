import asyncio
import os
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

try:
    import httpx  # noqa: F401
except ModuleNotFoundError:
    sys.modules["httpx"] = SimpleNamespace(AsyncClient=None, Timeout=lambda **kwargs: kwargs)
import text_router_v114 as router


class FakeResponse:
    def __init__(self, status, payload=None, text=""):
        self.status_code = status
        self._payload = payload or {}
        self.text = text
        self.headers = {"x-request-id": "request-1"}

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class FakeClient:
    calls = []

    def __init__(self, **_kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        pass

    async def post(self, _url, headers, json):
        self.__class__.calls.append(json["model"])
        if json["model"].startswith("gpt-5"):
            return FakeResponse(404, text="Your organization must be verified to use the model")
        return FakeResponse(200, {
            "output_text": "fallback-ok",
            "usage": {"input_tokens": 10, "output_tokens": 2},
        })


class VerificationFallbackTests(unittest.TestCase):
    def setUp(self):
        FakeClient.calls.clear()
        router._MODEL_DENIAL_CACHE.clear()

    def _call(self):
        module = SimpleNamespace(OPENAI_API_KEY="test-key", log=None)
        return asyncio.run(router._responses_call(
            module, "answer", [{"role": "user", "content": "hello"}],
            "gpt-5-mini", "low", 100,
        ))

    def test_verification_denial_falls_back_once_and_is_cached(self):
        async def models(_mod, _primary):
            return ["gpt-5-mini", "gpt-5", "gpt-4.1-mini"]

        with patch.object(router, "_resolve_models", models), \
             patch.object(router.httpx, "AsyncClient", FakeClient), \
             patch.dict(os.environ, {"OPENAI_API_KEY": "test-key"}, clear=False):
            self.assertEqual("fallback-ok", self._call())
            self.assertEqual(["gpt-5-mini", "gpt-4.1-mini"], FakeClient.calls)
            FakeClient.calls.clear()
            self.assertEqual("fallback-ok", self._call())
            self.assertEqual(["gpt-4.1-mini"], FakeClient.calls)


class ProviderDelegationTests(unittest.TestCase):
    def test_one_attempt_request_delegates_once_without_router_retries(self):
        calls = []
        async def original_text(*args, max_attempts=3):
            calls.append(max_attempts)
            return 'translation'
        async def original_vision(*args): return 'vision'
        async def no_router(*args, **kwargs):
            raise AssertionError('one-attempt request must use single-attempt route')
        module = SimpleNamespace(ask_openai_text=original_text, ask_openai_vision=original_vision, log=None)
        with patch.dict(os.environ, {'TEXT_PROVIDER':'openai'}, clear=False), patch.object(router, '_responses_call', no_router):
            router.patch_runtime(module)
            result = asyncio.run(module.ask_openai_text('hello', max_attempts=1))
        self.assertEqual(result, 'translation')
        self.assertEqual(calls, [1])

    def test_comet_provider_keeps_the_configured_runtime_text_route(self):
        calls = []

        async def original_text(user_text, web_ctx="", user_id=None, chat_id=None, extra_system=""):
            calls.append((user_text, web_ctx, user_id, chat_id, extra_system))
            return "comet-ok"

        async def original_vision(_user_text, _img_b64, _mime):
            return "vision-ok"

        async def must_not_call_official_openai(*_args, **_kwargs):
            raise AssertionError("official OpenAI route must not run for TEXT_PROVIDER=comet")

        module = SimpleNamespace(
            ask_openai_text=original_text,
            ask_openai_vision=original_vision,
            log=None,
        )

        with patch.dict(os.environ, {"TEXT_PROVIDER": "comet"}, clear=False), \
             patch.object(router, "_responses_call", must_not_call_official_openai):
            self.assertTrue(router.patch_runtime(module))
            result = asyncio.run(module.ask_openai_text(
                "hello", "search context", 11, 22, "extra",
            ))

        self.assertEqual("comet-ok", result)
        self.assertEqual([("hello", "search context", 11, 22, "extra")], calls)


if __name__ == "__main__":
    unittest.main()

