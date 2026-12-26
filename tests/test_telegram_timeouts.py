import unittest

from neyrobot_prod.telegram_timeouts import apply_telegram_timeouts, telegram_timeouts


class _RecordingBuilder:
    def __init__(self):
        self.calls = {}

    def __getattr__(self, name):
        def setter(value):
            self.calls[name] = value
            return self
        return setter


class TelegramTimeoutsTest(unittest.TestCase):
    def test_defaults_are_longer_than_library_defaults(self):
        t = telegram_timeouts({})
        self.assertEqual(t, {"connect": 20.0, "read": 60.0, "write": 30.0, "media_write": 180.0, "pool": 30.0})

    def test_environment_overrides(self):
        t = telegram_timeouts({"TELEGRAM_READ_TIMEOUT_S": "90", "TELEGRAM_MEDIA_WRITE_TIMEOUT_S": " 240.5 "})
        self.assertEqual(t["read"], 90.0)
        self.assertEqual(t["media_write"], 240.5)
        self.assertEqual(t["connect"], 20.0)

    def test_invalid_values_fall_back_to_defaults(self):
        bad = {
            "TELEGRAM_CONNECT_TIMEOUT_S": "abc",
            "TELEGRAM_READ_TIMEOUT_S": "nan",
            "TELEGRAM_WRITE_TIMEOUT_S": "inf",
            "TELEGRAM_MEDIA_WRITE_TIMEOUT_S": "0",
            "TELEGRAM_POOL_TIMEOUT_S": "100000",
        }
        self.assertEqual(telegram_timeouts(bad), telegram_timeouts({}))

    def test_apply_sets_all_five_timeouts_and_returns_builder(self):
        builder = _RecordingBuilder()
        result = apply_telegram_timeouts(builder, {})
        self.assertIs(result, builder)
        self.assertEqual(
            builder.calls,
            {
                "connect_timeout": 20.0,
                "read_timeout": 60.0,
                "write_timeout": 30.0,
                "media_write_timeout": 180.0,
                "pool_timeout": 30.0,
            },
        )

    def test_real_application_builder_accepts_the_settings(self):
        try:
            from telegram.ext import ApplicationBuilder
        except ImportError:  # python-telegram-bot is not installed in this environment
            self.skipTest("python-telegram-bot not installed")
        # Do not call build(): repository patches wrap it and need a full runtime.
        builder = apply_telegram_timeouts(ApplicationBuilder().token("123:TEST"), {})
        self.assertEqual(builder._connect_timeout, 20.0)
        self.assertEqual(builder._read_timeout, 60.0)
        self.assertEqual(builder._write_timeout, 30.0)
        self.assertEqual(builder._media_write_timeout, 180.0)
        self.assertEqual(builder._pool_timeout, 30.0)


if __name__ == "__main__":
    unittest.main()
