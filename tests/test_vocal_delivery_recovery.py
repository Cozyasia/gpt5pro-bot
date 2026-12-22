import os
import tempfile
import time
import unittest

from neyrobot_prod import vocal_delivery_recovery as vdr


class RecoveryTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.dir, "42"))

    def _clip(self, token, age_s=60, size=2048, user="42"):
        path = os.path.join(self.dir, user, f"{token}_video.mp4")
        with open(path, "wb") as fh:
            fh.write(b"x" * size)
        when = time.time() - age_s
        os.utime(path, (when, when))
        return path

    def test_finds_recent_saved_clip_once(self):
        self._clip("aaaaaaaaaaaa")
        self.assertEqual(vdr.find_undelivered(self.dir), [(42, "aaaaaaaaaaaa")])
        vdr.mark_notified(self.dir, 42, "aaaaaaaaaaaa")
        self.assertEqual(vdr.find_undelivered(self.dir), [])

    def test_skips_old_tiny_and_foreign_files(self):
        self._clip("bbbbbbbbbbbb", age_s=2 * 86400)
        self._clip("cccccccccccc", size=10)
        open(os.path.join(self.dir, "42", "dddddddddddd_audio.mp3"), "wb").write(b"x" * 4096)
        self.assertEqual(vdr.find_undelivered(self.dir), [])

    def test_orphan_marker_is_removed(self):
        path = self._clip("eeeeeeeeeeee")
        vdr.mark_notified(self.dir, 42, "eeeeeeeeeeee")
        os.unlink(path)  # delivered by the retry button
        vdr.find_undelivered(self.dir)
        self.assertFalse(os.path.exists(path + ".notified"))

    def test_missing_dir_is_empty(self):
        self.assertEqual(vdr.find_undelivered(os.path.join(self.dir, "nope")), [])


if __name__ == "__main__":
    unittest.main()
