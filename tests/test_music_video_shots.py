import json
import unittest

from music_video_scene_plan import scene_plan_from_dict
from neyrobot_prod import music_video_shots as ms


def _model_answer(count, types=None, faces=None):
    types = types or ["story", "performance"] * count
    faces = faces or ["hidden"] * count
    return "noise " + json.dumps({"shots": [
        {"shot": i + 1, "type": types[i], "face": faces[i], "location": f"place {i + 1}", "wardrobe": "officer uniform",
         "camera": "slow dolly", "action": f"action {i + 1}", "start_state": "s", "end_state": "e"}
        for i in range(count)
    ]})


class TimelineTest(unittest.TestCase):
    def test_lengths(self):
        self.assertEqual(ms.shot_lengths(10, 9), [10])
        self.assertEqual(ms.shot_lengths(15, 9), [8, 7])
        self.assertEqual(ms.shot_lengths(30, 9), [8, 8, 7, 7])
        self.assertEqual(ms.shot_lengths(33, 9), [7, 7, 7, 6, 6])
        self.assertEqual(ms.shot_lengths(60, 9), [8, 8, 8, 8, 7, 7, 7, 7])
        self.assertEqual(sum(ms.shot_lengths(47, 9)), 47)
        self.assertTrue(all(2 <= x <= 10 for x in ms.shot_lengths(47, 9)))

    def test_too_long_for_limit(self):
        with self.assertRaises(ValueError):
            ms.shot_lengths(120, 9)


class PlanTest(unittest.TestCase):
    def _plan(self, duration, vocal_start, types=None):
        spans = ms.timeline(duration, 9)
        shots = ms.parse_shots(_model_answer(len(spans), types), len(spans))
        shots = ms.assign_performance(shots, spans, vocal_start, True)
        payload = ms.plan_payload(shots, spans, duration_s=duration, aspect="9:16", vocal_start_s=vocal_start)
        return scene_plan_from_dict(payload, expected_duration_s=duration, expected_aspect="9:16", require_lip_sync=True)

    def test_thirty_seconds_validates_as_four_location_blocks(self):
        plan = self._plan(30, 0.0)
        self.assertEqual(len(plan.scenes), 4)
        self.assertTrue(ms.is_shot_plan(plan))
        self.assertEqual([s.has_lip_sync for s in plan.scenes], [False, True] * 2)  # only performance shots sing
        self.assertIn("LOCATION: place 2", plan.scenes[1].world_state[0])

    def test_no_singing_before_vocals(self):
        plan = self._plan(30, 17.0, types=["performance"] * 4)
        self.assertFalse(plan.scenes[0].has_lip_sync)
        self.assertFalse(plan.scenes[1].has_lip_sync)
        self.assertTrue(any(s.has_lip_sync for s in plan.scenes))

    def test_all_story_answer_still_gets_singing(self):
        plan = self._plan(30, 0.0, types=["story"] * 4)
        self.assertGreaterEqual(sum(s.has_lip_sync for s in plan.scenes), 2)

    def test_wrong_shot_count_is_rejected(self):
        with self.assertRaises(ValueError):
            ms.parse_shots(_model_answer(4), 6)


class StorySingingTest(unittest.TestCase):
    def test_only_performance_shots_sing_and_story_lips_stay_closed(self):
        spans = ms.timeline(24, 9)
        shots = ms.parse_shots(_model_answer(3, ["story", "performance", "story"], ["visible", "visible", "hidden"]), 3)
        payload = ms.plan_payload(shots, spans, duration_s=24, aspect="9:16", vocal_start_s=0.0)
        plan = scene_plan_from_dict(payload, expected_duration_s=24, expected_aspect="9:16")
        self.assertEqual([s.has_lip_sync for s in plan.scenes], [False, True, False])
        story = ms.shot_render_prompt(plan.scenes[0], 1, 3, "r")
        self.assertIn("NOT singing: lips closed", story)
        self.assertNotIn("sings while moving", story)
        self.assertIn("ONE continuous take", story)
        self.assertIn("no subtitles", story)

    def test_missing_face_field_defaults_to_visible(self):
        raw = json.dumps({"shots": [{"type": "story", "location": "l", "action": "a"}]})
        self.assertEqual(ms.parse_shots(raw, 1)[0]["face"], "visible")


class PromptTest(unittest.TestCase):
    def test_render_prompt_declares_cut_and_framing(self):
        spans = ms.timeline(15, 9)
        shots = ms.assign_performance(ms.parse_shots(_model_answer(3), 3), spans, 0.0, True)
        payload = ms.plan_payload(shots, spans, duration_s=15, aspect="9:16", vocal_start_s=0.0)
        plan = scene_plan_from_dict(payload, expected_duration_s=15, expected_aspect="9:16")
        text = ms.shot_render_prompt(plan.scenes[1], 2, 3, "single lead protagonist")
        self.assertIn("hard cut", text)
        self.assertIn("CLOSE-UP, head and shoulders", text)
        self.assertNotIn("no teleportation", text)

    def test_request_lists_fixed_timeline(self):
        text = ms.build_request(music_brief="m", video_brief="v", duration_s=15,
                                spans=ms.timeline(15, 9), vocal_start_s=0.0)
        self.assertIn("shot 2: 8-15 s", text)

    def test_single_scene_plan_is_not_shot_mode(self):
        class P:
            scenes = ()
        self.assertFalse(ms.is_shot_plan(P()))


class AspectTest(unittest.TestCase):
    def _img(self, w, h):
        from io import BytesIO
        from PIL import Image
        buf = BytesIO()
        Image.new("RGB", (w, h), (90, 120, 150)).save(buf, format="PNG")
        return buf.getvalue()

    def _size(self, data):
        from io import BytesIO
        from PIL import Image
        with Image.open(BytesIO(data)) as img:
            return img.size

    def test_landscape_keyframe_becomes_vertical(self):
        w, h = self._size(ms.fit_image_to_aspect(self._img(1536, 864), "9:16"))
        self.assertAlmostEqual(w / h, 9 / 16, delta=0.01)

    def test_vertical_keyframe_keeps_ratio(self):
        w, h = self._size(ms.fit_image_to_aspect(self._img(720, 1280), "9:16"))
        self.assertAlmostEqual(w / h, 9 / 16, delta=0.01)

    def test_prompt_forbids_collage(self):
        class C:
            action = "SHOT 2 | TYPE: story | LOCATION: x | CAMERA: y | ACTION: z"
            start_state = "s"; end_state = "e"; world_state = ("LOCATION: x",)
        self.assertIn("VERTICAL 9:16", ms.shot_render_prompt(C(), 2, 6, "r"))


if __name__ == "__main__":
    unittest.main()
