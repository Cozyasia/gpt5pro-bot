import json
import os
import unittest

os.environ.setdefault("BOT_TOKEN", "123456:test-token")
os.environ.setdefault("PUBLIC_URL", "https://test.onrender.com")
os.environ.setdefault("OPENAI_API_KEY", "sk-test")
import main
from music_video_scene_plan import scene_plan_from_dict
from neyrobot_prod import clip_cost
from neyrobot_prod import music_video_shots as ms


def _plan(duration, types):
    spans = ms.timeline(duration, 9)
    raw = json.dumps({"shots": [{"type": t, "location": f"p{i}", "action": "a"} for i, t in enumerate(types)]})
    shots = ms.assign_performance(ms.parse_shots(raw, len(spans)), spans, 0.0, True)
    payload = ms.plan_payload(shots, spans, duration_s=duration, aspect="9:16", vocal_start_s=0.0)
    return scene_plan_from_dict(payload, expected_duration_s=duration, expected_aspect="9:16", require_lip_sync=True)


class ClipCostTest(unittest.TestCase):
    def test_block_costs(self):
        self.assertAlmostEqual(clip_cost.block_cost_usd(8, True), 8 * 0.115 + 0.532 + 0.08)
        self.assertAlmostEqual(clip_cost.block_cost_usd(5, False), 0.572)
        self.assertAlmostEqual(clip_cost.block_cost_usd(7.5, False), 2 * 0.572)

    def test_reserve_covers_every_layout(self):
        for duration in (15, 30, 60):
            count = len(ms.timeline(duration, 9))
            for types in (["performance"] * count, ["story"] * count, (["story", "performance"] * 9)[:count]):
                plan = _plan(duration, types)
                blocks = [(float(s.duration_s), ms.is_performance(s)) for s in plan.scenes]
                reserve = main._vocal_clip_reserve_usd(plan, duration, sum(s.has_lip_sync for s in plan.scenes), "heygen")
                with self.subTest(duration=duration, types=types[:2]):
                    self.assertGreaterEqual(reserve, clip_cost.plan_cost_usd(blocks))
                    self.assertGreaterEqual(reserve, main._vocal_clip_provider_cost_usd(duration, 1, "heygen"))

    def test_non_shot_plan_keeps_legacy_reserve(self):
        self.assertEqual(main._vocal_clip_reserve_usd(None, 10, 1, "heygen"),
                         main._vocal_clip_provider_cost_usd(10, 1, "heygen"))


if __name__ == "__main__":
    unittest.main()
