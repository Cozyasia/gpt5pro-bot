import asyncio
import os
import tempfile
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("BOT_TOKEN", "123456:test-token")
os.environ.setdefault("PUBLIC_URL", "https://test.onrender.com")
os.environ.setdefault("OPENAI_API_KEY", "sk-test")
import main
from neyrobot_prod import vocal_separation_local as vsl


class FakeProc:
    def __init__(self, dst, data, code=0):
        self.dst, self.data, self.returncode = dst, data, code

    async def communicate(self):
        if self.returncode == 0:
            with open(self.dst, "wb") as fh:
                fh.write(self.data)
        return b"", b"boom" if self.returncode else b""

    async def wait(self):
        return self.returncode


class DriverAudioTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.update = MagicMock()
        self.update.effective_message.reply_text = AsyncMock()
        self.saved = {}

    async def _run(self, code=0, stem_seconds=30.0):
        async def fake_exec(*args, **kwargs):
            return FakeProc(args[4], b"STEM", code)

        with patch.object(vsl, "available", return_value=True), \
             patch.object(main, "_load_vocal_job_file_path", return_value=None), \
             patch.object(main, "_save_vocal_job_file", side_effect=lambda *a: self.saved.setdefault("stem", a[4])), \
             patch.object(main, "_vocal_audio_duration_seconds_sync", return_value=stem_seconds, create=True), \
             patch.object(asyncio, "create_subprocess_exec", side_effect=fake_exec):
            return await main._resolve_vocal_driver_audio(
                self.update, b"MIX", 30.0, user_id=1, token="t", manifest={}, provider_state=lambda *a: None)

    async def test_uses_stem_from_child_process(self):
        self.assertEqual(await self._run(), b"STEM")
        self.assertEqual(self.saved["stem"], b"STEM")

    async def test_child_failure_falls_back_to_mix(self):
        self.assertEqual(await self._run(code=1), b"MIX")

    async def test_length_mismatch_falls_back_to_mix(self):
        self.assertEqual(await self._run(stem_seconds=20.0), b"MIX")

    async def test_cached_stem_is_reused_without_child(self):
        with tempfile.NamedTemporaryFile(delete=False) as fh:
            fh.write(b"CACHED")
        try:
            with patch.object(main, "_load_vocal_job_file_path", return_value=fh.name), \
                 patch.object(asyncio, "create_subprocess_exec") as spawn:
                out = await main._resolve_vocal_driver_audio(
                    self.update, b"MIX", 30.0, user_id=1, token="t", manifest={}, provider_state=lambda *a: None)
            self.assertEqual(out, b"CACHED")
            spawn.assert_not_called()
        finally:
            os.unlink(fh.name)


if __name__ == "__main__":
    unittest.main()
