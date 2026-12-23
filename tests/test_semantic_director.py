import asyncio
import json
import unittest

from music_video_scene_plan import scene_plan_from_dict
from neyrobot_prod import edit_plan as ep
from neyrobot_prod import music_mood as mm
from neyrobot_prod import music_video_shots as shots_mod
from neyrobot_prod import semantic_director as sd
from neyrobot_prod import shot_review as review
from neyrobot_prod import song_map as sm
from neyrobot_prod import treatment as tr
from tests.test_song_map import PAYLOAD
from tests.test_treatment import RAW as TREATMENT_RAW

SONG = sm.build(PAYLOAD, 30)
TREATMENT = tr.parse(TREATMENT_RAW, SONG)


def _shot_list(n, copy_lyrics=False):
    shots = []
    for i in range(1, n + 1):
        shots.append({
            "shot": i, "type": "story", "face": "hidden" if i == 1 else "visible",
            "location_name": "night street" if i % 2 else "rooftop",
            "location": "", "wardrobe": "same as reference", "camera": "slow push-in",
            "action": ("he whispers ты моя звезда над городом" if copy_lyrics and i == 2 else f"action {i}"),
            "cutaway": f"detail {i}", "cutaway_line": "L1", "lyric_refs": ["L99"], "why": f"why {i}",
            "emotion": "sad", "start_state": "s", "end_state": "e",
        })
    return json.dumps({"shots": shots}, ensure_ascii=False)


class FakeAsk:
    def __init__(self, critic="{}", copy_lyrics=False, fail_critic=False):
        self.calls, self.critic, self.copy, self.fail = [], critic, copy_lyrics, fail_critic

    async def __call__(self, prompt, system):
        self.calls.append(system)
        if "editor" in system:
            if self.fail:
                raise TimeoutError
            return self.critic
        count = prompt.count("\n  shot ")
        return _shot_list(count, self.copy)


def _plan(ask):
    return asyncio.run(sd.plan(song=SONG, treatment=TREATMENT, music_brief="поп", video_brief="ночь",
                               aspect="9:16", require_lip_sync=True, ask=ask, max_blocks=9))


class SemanticDirectorTest(unittest.TestCase):
    def test_plan_is_valid_and_follows_lines(self):
        ask = FakeAsk()
        payload, report = _plan(ask)
        plan = scene_plan_from_dict(json.loads(json.dumps(payload)), expected_duration_s=30,
                                    expected_aspect="9:16", require_lip_sync=True)
        self.assertEqual(len(ask.calls), 2)  # shot list + exactly one critic pass
        self.assertEqual([s.start_s for s in plan.scenes], report["bounds"][:-1])
        # the chorus (L3..L5, 8-14.5 s) sits on the chorus location
        chorus = [s for s in report["shots"] if s["section"] == "chorus"]
        self.assertTrue(chorus and all(s["location"] == "rooftop" for s in chorus))
        # sung scenes alternate: sings to camera, then a story scene under voice-over, then sings again
        sung = [s["type"] for s in report["shots"] if s["lines"]]
        self.assertEqual(sung[0], "performance")
        self.assertTrue(all(a != b for a, b in zip(sung, sung[1:])), sung)
        self.assertTrue(any(s.has_lip_sync for s in plan.scenes))
        for shot in report["shots"]:
            self.assertNotIn("L99", shot["lines"] or [])
        # shot 1 shows the face even though the model hid it
        self.assertIn("FACE: visible", plan.scenes[0].action)
        # the insert sits on a line after the first one of its scene
        for scene in plan.scenes:
            at = shots_mod.cutaway_at(scene)
            if at is not None:
                self.assertTrue(scene.start_s < at < scene.end_s)
        self.assertEqual(shots_mod.mood_of(plan.scenes[0]), "sad")
        self.assertNotIn("CUTAWAY_AT", shots_mod.shot_render_prompt(plan.scenes[0], 1, len(plan.scenes), "singer"))
        self.assertIn("HORIZONTAL 16:9", shots_mod.shot_render_prompt(plan.scenes[0], 1, 4, "singer", aspect="16:9"))
        self.assertIn("SQUARE 1:1", shots_mod.cutaway_render_prompt(plan.scenes[0], 1, "singer", False, aspect="1:1"))
        self.assertIn("VERTICAL 9:16", shots_mod.cutaway_render_prompt(plan.scenes[0], 1, "singer", False))

    def test_line_plan_keeps_its_cuts_through_the_phrase_retime(self):
        import array
        import ast
        import logging
        import pathlib
        from neyrobot_prod import vocal_intervals as vi
        payload, report = _plan(FakeAsk())
        plan = scene_plan_from_dict(json.loads(json.dumps(payload)), expected_duration_s=30,
                                    expected_aspect="9:16", require_lip_sync=True)
        self.assertTrue(shots_mod.is_line_plan(plan))
        self.assertNotIn("CUTS:", shots_mod.shot_render_prompt(plan.scenes[1], 2, len(plan.scenes), "singer"))
        source = (pathlib.Path(__file__).resolve().parents[1] / "main.py").read_text(encoding="utf-8")
        node = next(n for n in ast.parse(source).body
                    if isinstance(n, ast.FunctionDef) and n.name == "_retime_shot_plan_on_phrases")
        ns = {"json": json, "scene_plan_from_dict": scene_plan_from_dict, "log": logging.getLogger("t"),
              "_ffmpeg_exe": lambda: "ffmpeg"}
        exec(compile(ast.Module([node], []), "main.py", "exec"), ns)
        original = vi.voice_band_pcm
        vi.voice_band_pcm = lambda *a, **k: array.array("h", [0] * 16000 * 30)
        try:
            kept, _cuts = ns["_retime_shot_plan_on_phrases"](plan, b"x", 30)
        finally:
            vi.voice_band_pcm = original
        self.assertIs(kept, plan)

    def test_lyrics_never_reach_prompts(self):
        payload, report = _plan(FakeAsk(copy_lyrics=True))
        text = json.dumps(payload, ensure_ascii=False)
        self.assertNotIn("звезда над городом", text)
        self.assertTrue(any("lyrics removed" in p for p in report["problems"]))

    def test_critic_rewrites_weak_shot_and_failure_is_skipped(self):
        critic = json.dumps({"shots": [{"shot": 2, "score": 2, "issue": "literal",
                                        "rewrite": {"action": "she lets a paper star fly off the roof"}},
                                       {"shot": 1, "score": 5, "rewrite": {"action": "ignored"}}]})
        payload, report = _plan(FakeAsk(critic=critic))
        self.assertIn("paper star", payload["scenes"][1]["action"])
        self.assertNotIn("ignored", payload["scenes"][0]["action"])
        self.assertEqual({r["shot"]: r["rewritten"] for r in report["scores"]}, {2: True, 1: False})
        payload, report = _plan(FakeAsk(fail_critic=True))
        self.assertTrue(any("critic skipped" in p for p in report["problems"]))

    def test_report_has_no_lyrics(self):
        _, report = _plan(FakeAsk())
        self.assertNotIn("звезда", json.dumps(report, ensure_ascii=False))

    def test_unusable_song(self):
        self.assertFalse(sd.usable(sm.build({"segments": [{"start": 1, "end": 3, "text": "о"}]}, 30)))
        self.assertTrue(sd.usable(SONG))

    def test_director_prompts_hand_out_no_song_specific_answer(self):
        blocks = shots_mod.line_blocks(SONG, sm.block_bounds(SONG), TREATMENT)
        req = shots_mod.build_line_request(treatment={**TREATMENT, "world": {}}, blocks=blocks, music_brief="",
                                           video_brief="", duration_s=30, vocal_start_s=0.5).lower()
        for word in ("officer", "flag", "memorial", "oath", "salut"):
            self.assertNotIn(word, req)

    def test_story_shots_get_a_real_camera_move(self):
        self.assertEqual(shots_mod.story_camera("slow push-in", 1), shots_mod.CAMERA_MOVES[0])
        self.assertEqual(shots_mod.story_camera("", 2), shots_mod.CAMERA_MOVES[1])
        self.assertEqual(shots_mod.story_camera("whip pan to the window", 3), "whip pan to the window")
        payload, _ = _plan(FakeAsk())
        for scene in payload["scenes"]:
            if "TYPE: story" in scene["action"]:
                self.assertNotIn("CAMERA: slow push-in", scene["action"])

    def test_avatar_gets_only_its_own_action(self):
        from neyrobot_prod import vocal_scene_engine as vse
        action = ("SHOT 2 | TYPE: performance | ACTION: sings at the desk | MOOD: sad, cold light | "
                  "CUTAWAY: a hand raised to the head by the wall")
        prompt = vse.avatar_prompt("", action, "")
        self.assertIn("sings at the desk", prompt)
        self.assertNotIn("hand raised", prompt)
        self.assertIn("does not pull back", prompt)

    def test_three_shots_in_one_place_get_moved(self):
        payload, report = _plan(FakeAsk())
        shots = [{"location_name": "night street", "location": "street", "face": "visible", "lyric_refs": ["L1"],
                  "why": "w", "action": "a", "cutaway": "", "start_state": "", "end_state": "", "type": "story"}
                 for _ in range(3)]
        blocks = [{"section": "verse", "lines": [{"id": "L1"}], "start": i * 8.0, "end": i * 8.0 + 8, "shot": i + 1}
                  for i in range(3)]
        problems = review.apply_rules(shots, blocks, SONG, TREATMENT)
        self.assertEqual(shots[1]["location_name"], "rooftop")
        self.assertTrue(any("moved to rooftop" in p for p in problems))

    def test_sung_shot_must_be_the_closest(self):
        import cv2, numpy as np
        from neyrobot_prod import shot_qc as qc
        blank = cv2.imencode(".jpg", np.full((640, 360, 3), 128, np.uint8))[1].tobytes()
        self.assertEqual(qc.face_share(blank), 0.0)
        self.assertEqual(qc.face_share(b"not an image"), 0.0)
        self.assertTrue(shots_mod.needs_closer(0.0))
        self.assertTrue(shots_mod.needs_closer(0.19, "9:16"))
        self.assertFalse(shots_mod.needs_closer(0.26, "9:16"))
        self.assertTrue(shots_mod.needs_closer(0.26, "16:9"))
        # hard floor: under it the shot is filmed without singing
        self.assertFalse(shots_mod.can_sing(0.13, "9:16"))
        self.assertTrue(shots_mod.can_sing(0.15, "9:16"))
        self.assertFalse(shots_mod.can_sing(0.18, "16:9"))
        self.assertTrue(shots_mod.can_sing(0.0))  # no face found = unknown, keeps singing
        payload, _ = _plan(FakeAsk())
        plan = scene_plan_from_dict(json.loads(json.dumps(payload)), expected_duration_s=30,
                                    expected_aspect="9:16", require_lip_sync=True)
        sung = next(sc for sc in plan.scenes if shots_mod.is_performance(sc))
        story = next(sc for sc in plan.scenes if not shots_mod.is_performance(sc))
        self.assertIn("CLOSE-UP", shots_mod.shot_render_prompt(sung, 1, 4, "singer"))
        self.assertIn("never a face close-up", shots_mod.shot_render_prompt(story, 2, 4, "singer"))

    def test_silent_shot_prompt_never_says_sing(self):
        payload, _ = _plan(FakeAsk())
        plan = scene_plan_from_dict(json.loads(json.dumps(payload)), expected_duration_s=30,
                                    expected_aspect="9:16", require_lip_sync=True)
        sung = next(sc for sc in plan.scenes if shots_mod.is_performance(sc))
        sung = sung.__class__(**{**{f: getattr(sung, f) for f in sung.__slots__},
                                 "action": sung.action.replace("ACTION: ", "ACTION: sings to camera, ")})
        silent = shots_mod.silent_contract(sung)
        self.assertIn("TYPE: story", silent.action)
        self.assertNotIn("sings", silent.action)
        self.assertIn("NOT singing", shots_mod.shot_render_prompt(silent, 1, 4, "singer"))

    def test_cutaway_window_prefers_its_line(self):
        cuts = [2.0, 5.0, 8.0, 11.0, 14.0]
        self.assertEqual(ep.cutaway_window(0, 16, cuts, prefer_s=11.0)[0], 11.0)
        self.assertEqual(ep.cutaway_window(0, 16, cuts)[0], ep.cutaway_window(0, 16, cuts, prefer_s=None)[0])

    def test_copied_lyrics_detects_four_words(self):
        self.assertTrue(review.copied_lyrics("Ты, моя звезда над морем", SONG))
        self.assertFalse(review.copied_lyrics("моя звезда", SONG))

    def test_mood_emotions_are_known(self):
        self.assertIn("sad", mm.EMOTIONS)


if __name__ == "__main__":
    unittest.main()
