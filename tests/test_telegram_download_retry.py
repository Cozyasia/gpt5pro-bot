import asyncio
import unittest

from telegram.error import BadRequest, TimedOut

from neyrobot_prod.telegram_download import download_media_bytes


class _File:
    def __init__(self, payload, fail_times=0, error=TimedOut):
        self.payload = payload
        self.fail_times = fail_times
        self.error = error
        self.calls = 0

    async def download_to_memory(self, out):
        self.calls += 1
        out.write(self.payload[:3])  # partial write that must never leak into the result
        if self.calls <= self.fail_times:
            raise self.error("boom")
        out.seek(0)
        out.truncate()
        out.write(self.payload)


class _Bot:
    def __init__(self, file):
        self.file = file
        self.get_file_calls = 0

    async def get_file(self, file_id):
        self.get_file_calls += 1
        return self.file


async def _no_sleep(_seconds):
    return None


class DownloadRetryTest(unittest.TestCase):
    def test_retries_timeouts_and_returns_complete_payload(self):
        file = _File(b"complete-audio", fail_times=2)
        bot = _Bot(file)
        raw = asyncio.run(download_media_bytes(bot, "id", sleep=_no_sleep))
        self.assertEqual(raw, b"complete-audio")
        self.assertEqual(file.calls, 3)
        self.assertEqual(bot.get_file_calls, 3)

    def test_gives_up_after_three_timeouts(self):
        file = _File(b"x", fail_times=99)
        with self.assertRaises(TimedOut):
            asyncio.run(download_media_bytes(_Bot(file), "id", sleep=_no_sleep))
        self.assertEqual(file.calls, 3)

    def test_non_timeout_error_is_not_retried(self):
        file = _File(b"x", fail_times=99, error=BadRequest)
        with self.assertRaises(BadRequest):
            asyncio.run(download_media_bytes(_Bot(file), "id", sleep=_no_sleep))
        self.assertEqual(file.calls, 1)

    def test_first_try_success_makes_one_call(self):
        file = _File(b"ok")
        raw = asyncio.run(download_media_bytes(_Bot(file), "id", sleep=_no_sleep))
        self.assertEqual((raw, file.calls), (b"ok", 1))


if __name__ == "__main__":
    unittest.main()
