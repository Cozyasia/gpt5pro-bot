import unittest
from unittest.mock import AsyncMock, patch
from types import SimpleNamespace
from neyrobot_prod.voice_quality_handler import run_voice_quality

class VoiceHandlerTests(unittest.IsolatedAsyncioTestCase):
    async def check_gate(self, uid, enabled, args, expected):
        msg = SimpleNamespace(reply_text=AsyncMock(), reply_audio=AsyncMock())
        update = SimpleNamespace(effective_message=msg, effective_user=SimpleNamespace(id=uid))
        with patch.dict("os.environ", {"NEYRONIX_VOICE_QA_ENABLED": enabled}), patch("neyrobot_prod.voice_quality_handler.httpx.AsyncClient") as client:
            await run_voice_quality(update, SimpleNamespace(args=args), 123)
            client.assert_not_called()
        msg.reply_audio.assert_not_called()
        self.assertIn(expected, msg.reply_text.call_args.args[0])

    async def test_non_owner(self):
        await self.check_gate(456, "1", ["confirm"], "владельцу")

    async def test_disabled(self):
        await self.check_gate(123, "0", ["confirm"], "отключён")

    async def test_default_requires_confirmation(self):
        await self.check_gate(123, "1", [], "/voice_quality_test confirm")

    async def test_confirmation_required(self):
        await self.check_gate(123, "1", [], "/voice_quality_test confirm")
