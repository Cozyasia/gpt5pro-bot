import os
import subprocess
import tempfile
import unittest

import numpy as np

from neyrobot_prod import grade


class GradeTest(unittest.TestCase):
    def test_gain_is_limited(self):
        self.assertEqual(grade.gains(np.array([200.0, 100.0, 100.0]), np.array([100.0, 100.0, 120.0])), (1.12, 1.0, 0.88))

    def test_second_shot_moves_toward_first(self):
        d = tempfile.mkdtemp()
        a, b = os.path.join(d, "a.mp4"), os.path.join(d, "b.mp4")
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=0x806040:size=64x112:rate=24", "-t", "2", a], check=True)
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=0x6a6a6a:size=64x112:rate=24", "-t", "2", b], check=True)
        out = grade.match_to_first([a, b])
        self.assertEqual(out[0], a)
        before = np.abs(grade.channel_means(a) - grade.channel_means(b)).sum()
        after = np.abs(grade.channel_means(a) - grade.channel_means(out[1])).sum()
        self.assertLess(after, before)


if __name__ == "__main__":
    unittest.main()
