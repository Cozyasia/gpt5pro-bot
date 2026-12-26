import os
import tempfile
import unittest

import cv2
import numpy as np

from neyrobot_prod import shot_qc


def _scene(rng, tint):
    base = np.zeros((640, 360, 3), np.uint8)
    base[:] = tint
    noise = rng.integers(0, 40, size=base.shape, dtype=np.uint8)
    img = cv2.add(base, noise)
    cv2.circle(img, (180, 250), 80, (200, 180, 160), -1)  # a face-sized blob, no letters
    return cv2.GaussianBlur(img, (5, 5), 0)


def _write(path, frames, fps=24):
    out = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"mp4v"), fps, (360, 640))
    for f in frames:
        out.write(f)
    out.release()
    return path


class ShotQcTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        rng = np.random.default_rng(1)
        clean = [_scene(rng, (60, 80, 100)) for _ in range(96)]
        cls.clean = _write(os.path.join(cls.dir, "clean.mp4"), clean)
        subs = []
        for i, f in enumerate(clean):
            f = f.copy()
            if i >= 12:  # appears after the first frame, as the model's pseudo-subtitles did
                cv2.putText(f, "Lero RA bynlsity 1000BRG", (20, 500), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)
            subs.append(f)
        cls.subs = _write(os.path.join(cls.dir, "subs.mp4"), subs)
        morph = clean[:48] + [_scene(rng, (20, 150, 40)) for _ in range(48)]
        cls.morph = _write(os.path.join(cls.dir, "morph.mp4"), morph)

    def test_clean_shot_passes(self):
        result = shot_qc.check(self.clean)
        self.assertTrue(result["ok"], result)

    def test_burned_in_subtitles_are_caught(self):
        self.assertIn("text", shot_qc.check(self.subs)["problems"])

    def test_location_change_inside_a_shot_is_caught(self):
        self.assertIn("location_change", shot_qc.check(self.morph)["problems"])


class SubtitleDetectionTest(unittest.TestCase):
    @staticmethod
    def _frame(with_text):
        import numpy as np, cv2
        rng = np.random.default_rng(1)
        f = (rng.integers(40, 120, (640, 360, 3))).astype("uint8")
        cv2.rectangle(f, (40, 60), (160, 200), (235, 235, 235), -1)  # a bright window is not text
        if with_text:
            for k in range(2):
                y = 330 + k * 26
                cv2.putText(f, "SING ALONG LYRICS", (20, y), cv2.FONT_HERSHEY_SIMPLEX, 0.62, (0, 0, 0), 5, cv2.LINE_AA)
                cv2.putText(f, "SING ALONG LYRICS", (20, y), cv2.FONT_HERSHEY_SIMPLEX, 0.62, (245, 245, 245), 1, cv2.LINE_AA)
        return f

    def test_burned_in_captions_from_the_first_frame(self):
        from neyrobot_prod import shot_qc as q
        self.assertTrue(q.subtitles([self._frame(True) for _ in range(6)]))
        self.assertFalse(q.subtitles([self._frame(False) for _ in range(6)]))


if __name__ == "__main__":
    unittest.main()
