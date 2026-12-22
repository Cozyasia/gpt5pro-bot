import os
import subprocess
import tempfile
import unittest

from neyrobot_prod import block_edit as be
from neyrobot_prod import edit_plan as ep

# Fine vocal energy spans of the 60 s staging clip (22.12).
SPANS = [(0.9, 1.55), (2.05, 2.85), (5.05, 7.4), (8.85, 11.1), (12.75, 14.6), (16.3, 18.45), (20.6, 22.35),
         (24.35, 26.35), (27.7, 30.0), (32.15, 34.0), (36.2, 38.15), (39.85, 41.9), (43.75, 45.8),
         (47.7, 49.75), (51.55, 53.8), (55.35, 57.7), (58.8, 59.4)]


class EditPlanTest(unittest.TestCase):
    def setUp(self):
        self.cuts = ep.cut_points(SPANS, 60)

    def test_cut_points_sit_just_before_phrases_on_the_frame_grid(self):
        self.assertIn(ep.snap(12.75 - ep.ONSET_LEAD_S), self.cuts)
        self.assertTrue(all(abs(c * ep.FPS - round(c * ep.FPS)) < 1e-9 for c in self.cuts))

    def test_eight_blocks_move_onto_phrases_within_limits(self):
        bounds = ep.retime_bounds([8, 16, 24, 32, 39, 46, 53], self.cuts, 60)
        edges = [0.0, *bounds, 60.0]
        lengths = [b - a for a, b in zip(edges, edges[1:])]
        self.assertTrue(all(4.0 - 1e-6 <= x <= 10.0 + 1e-6 for x in lengths), lengths)
        on_cuts = sum(1 for b in bounds if b in self.cuts)
        self.assertGreaterEqual(on_cuts / len(bounds), 0.9)

    def test_no_slack_keeps_original_bounds(self):
        self.assertEqual(ep.retime_bounds([10, 20, 30, 40, 50], self.cuts, 60), [10.0, 20.0, 30.0, 40.0, 50.0])

    def test_cutaway_window_is_inside_block_and_phrase_aligned(self):
        w = ep.cutaway_window(10.0, 20.0, self.cuts)
        self.assertIsNotNone(w)
        s, e = w
        self.assertGreaterEqual(s - 10.0, 2.5)
        self.assertTrue(1.8 <= e - s <= 5.0)
        self.assertIn(s, self.cuts)

    def test_story_split_needs_more_than_one_take(self):
        self.assertIsNone(ep.story_split(0, 5, self.cuts))
        c = ep.story_split(10.0, 18.0, self.cuts)
        self.assertTrue(13.0 <= c <= 15.0)

    def test_no_vocals_still_plans(self):
        self.assertEqual(ep.cut_points([], 30), [])
        self.assertEqual(ep.story_split(0, 8, []), 4.0)
        self.assertIsNone(ep.cutaway_window(0, 8, []))


class BlockEditTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        cls.base = os.path.join(cls.dir, "base.mp4")
        cls.extra = os.path.join(cls.dir, "extra.mp4")
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=360x640:rate=24", "-t", "8", cls.base], check=True)
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=red:size=360x640:rate=24", "-t", "4.9", cls.extra], check=True)

    def _frames(self, path):
        out = subprocess.run(["ffprobe", "-v", "error", "-count_frames", "-show_entries", "stream=nb_read_frames",
                              "-of", "csv=p=0", path], capture_output=True, text=True).stdout
        return int(out.strip())

    def test_insert_keeps_exact_block_length(self):
        pieces = be.plan_pieces(self.base, self.extra, 10.0, 18.0, window=(12.5, 15.0))
        self.assertEqual([round(p[2], 2) for p in pieces], [2.5, 2.5, 3.0])
        self.assertEqual(pieces[2][1], 5.0)  # the performance take resumes in sync
        out = be.compose(pieces, os.path.join(self.dir, "o1.mp4"))
        self.assertEqual(self._frames(out), 192)

    def test_slow_fill_when_second_angle_is_missing(self):
        out = be.compose([(self.extra, 0.0, 4.9)], os.path.join(self.dir, "o2.mp4"), slow_fill_to=7.5)
        self.assertEqual(self._frames(out), 180)


if __name__ == "__main__":
    unittest.main()
