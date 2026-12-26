import unittest
from pathlib import Path

ROOT = Path(__file__).parents[1]


class StartWelcomeTimeoutGuardTests(unittest.TestCase):
    def test_welcome_guard_is_part_of_main_not_a_build_patch(self):
        dockerfile = ROOT.joinpath("Dockerfile").read_text(encoding="utf-8")
        self.assertNotIn("patch --batch", dockerfile)
        self.assertIn("NEYRONIX_START_VIDEO outcome_unknown", ROOT.joinpath("main.py").read_text(encoding="utf-8"))

    def test_timeout_delivery_outcome_suppresses_fallback(self):
        source = ROOT.joinpath("main.py").read_text(encoding="utf-8")
        start = source.index('log.info("NEYRONIX_START_VIDEO delivered')
        block = source[start:source.index("context.application.create_task(", start)]
        guarded = block.split("except (TimedOut, asyncio.TimeoutError) as e:", 1)[1].split("except Exception as e:", 1)[0]
        # An uncertain upload must not be followed by a second welcome message.
        self.assertIn("outcome_unknown", guarded)
        self.assertNotIn("reply_", guarded)


if __name__ == "__main__":
    unittest.main()
