import unittest
from pathlib import Path

from neyrobot_prod import identity_age_lock as lock


class AgeLockTest(unittest.TestCase):
    def test_lock_wraps_both_ends(self):
        text = lock.lock("BRIEF")
        self.assertTrue(text.startswith(lock.AGE_LOCK))
        self.assertTrue(text.endswith(lock.CLOTHING_LOCK))
        self.assertIn("BRIEF", text)

    def test_keeps_face_fullness_closed_lips_and_bright_face(self):
        text = lock.AGE_LOCK
        for phrase in ("never slim", "fullness of the cheeks", "lips are CLOSED", "even when the scene is dark"):
            self.assertIn(phrase, text)

    def test_clothing_lock_at_both_ends(self):
        text = lock.lock("BRIEF")
        self.assertEqual(text.count(lock.CLOTHING_LOCK), 2)
        self.assertIn("shoulder boards", lock.CLOTHING_LOCK)

    def test_lock_never_forbids_smoothing(self):
        for text in (lock.AGE_LOCK, lock.REFERENCE_VIEW_LOCK):
            self.assertNotIn("smooth skin", text.lower().replace("as smooth", ""))
            self.assertIn("never older", text)

    def test_main_prompts_no_longer_forbid_smoothing(self):
        source = Path(__file__).resolve().parents[1].joinpath("main.py").read_text(encoding="utf-8")
        self.assertNotIn("smooth skin or change age", source)
        self.assertNotIn("beautify or smooth skin", source)
        self.assertIn("_age_lock(parts[0][\"text\"])", source)


if __name__ == "__main__":
    unittest.main()
