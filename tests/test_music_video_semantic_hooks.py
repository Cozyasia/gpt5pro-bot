"""main.py hooks of the semantic directing stage, taken from the source without importing main."""
import ast
import pathlib
import re
import unittest
from types import SimpleNamespace

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

SOURCE = (pathlib.Path(__file__).resolve().parents[1] / "main.py").read_text(encoding="utf-8")
TREE = ast.parse(SOURCE)


def _function(name, namespace):
    node = next(n for n in TREE.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name)
    exec(compile(ast.Module([node], []), "main.py", "exec"), namespace)
    return namespace[name]


class SemanticHooksTest(unittest.TestCase):
    def test_lyrics_fix_owns_text_first(self):
        state = _function("_music_video_text_state", {"ContextTypes": SimpleNamespace(DEFAULT_TYPE=object)})
        ctx = SimpleNamespace(user_data={"awaiting_music_video_lyrics_fix": True, "music_video_draft_edit": "x"})
        self.assertEqual(state(ctx), "lyrics_fix")
        self.assertEqual(state(SimpleNamespace(user_data={})), "")

    def test_buttons_match_registered_pattern(self):
        kb = _function("_music_video_semantic_kb", {"InlineKeyboardButton": InlineKeyboardButton,
                                                    "InlineKeyboardMarkup": InlineKeyboardMarkup})
        pattern = re.search(r'_on_music_video_semantic_callback, pattern=r"([^"]+)"', SOURCE).group(1)
        first = [b.callback_data for row in kb("0123456789ab", 1).inline_keyboard for b in row]
        self.assertEqual(len(first), 4)
        self.assertIn("mvsem:own:0123456789ab", first)
        self.assertTrue(all(re.match(pattern, data) for data in first))
        last = [b.callback_data for row in kb("0123456789ab", 3).inline_keyboard for b in row]
        self.assertNotIn("mvsem:alt:0123456789ab", last)  # at most three ideas

    def test_voice_and_text_reach_the_idea_input(self):
        on_text = next(n for n in TREE.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "on_text")
        calls = {c.func.id for c in ast.walk(on_text) if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)}
        self.assertIn("_on_music_video_lyrics_fix", calls)

    def test_opening_frame_is_fitted_to_the_clip_aspect(self):
        for name in ("_prepare_music_video_reference_review", "_redo_music_video_reference_keyframe"):
            fn = next(n for n in TREE.body if isinstance(n, ast.AsyncFunctionDef) and n.name == name)
            names = {n.id for n in ast.walk(fn) if isinstance(n, ast.Name)}
            self.assertIn("_music_video_fit_keyframe", names, name)

    def test_format_choice_is_explicit_and_wins(self):
        ns = {"re": re}
        replace = _function("_music_video_replace_aspect_field", ns)
        aspect = _function("_music_video_aspect", ns)
        brief = replace("Длительность клипа: 30 секунд.\nВертикальный формат 9:16.\nкабинет", "16:9")
        self.assertEqual(aspect("[MUSIC_BRIEF]\nпесня 4:3\n[VIDEO_BRIEF]\n" + brief), "16:9")
        self.assertEqual(replace(brief, "1:1").count("Формат кадра"), 1)
        self.assertEqual(aspect("без формата"), "9:16")

    def test_semantic_card_buttons_match_the_draft_pattern(self):
        ns = {"InlineKeyboardButton": InlineKeyboardButton, "InlineKeyboardMarkup": InlineKeyboardMarkup,
              "MUSIC_VIDEO_ASPECTS": ("9:16", "16:9", "1:1")}
        kb = _function("_music_video_semantic_draft_kb", ns)("0123456789ab", "16:9", duration_locked=False)
        pattern = re.search(r'_on_music_video_draft_callback, pattern=r"([^"]+)"', SOURCE).group(1)
        datas = [b.callback_data for row in kb.inline_keyboard for b in row]
        self.assertTrue(all(re.match(pattern, d) for d in datas), datas)
        self.assertIn("mv:ar169:0123456789ab", datas)
        self.assertTrue(any(b.text.startswith("✅ ") and "16:9" in b.text for b in kb.inline_keyboard[0]))
        self.assertNotIn("mv:auto:0123456789ab", datas)  # no second director on this card

    def test_user_wishes_drop_system_lines(self):
        wishes = _function("_music_video_user_wishes", {"re": re})
        self.assertEqual(wishes("Формат кадра: 9:16.\nДлительность клипа: 30 секунд.\nкабинет с флагом"), "кабинет с флагом")

    def test_director_calls_carry_no_chat_memory(self):
        for name in ("_music_video_semantic_idea", "_music_video_semantic_build"):
            fn = next(n for n in TREE.body if isinstance(n, ast.AsyncFunctionDef) and n.name == name)
            for call in ast.walk(fn):
                if isinstance(call, ast.Call) and getattr(call.func, "id", "") == "ask_openai_text":
                    self.assertFalse({k.arg for k in call.keywords} & {"user_id", "chat_id"}, name)

    def test_photo_description_uses_the_working_endpoint(self):
        fn = next(n for n in TREE.body if isinstance(n, ast.FunctionDef) and n.name == "_music_video_hero_profile_sync")
        names = {n.id for n in ast.walk(fn) if isinstance(n, ast.Name)}
        self.assertIn("OPENAI_API_KEY", names)
        self.assertNotIn("_oai_text_client", names)

    def test_refused_avatar_shot_gets_no_lip_sync_pass(self):
        self.assertTrue("and idx not in avatar_refused_indexes):" in SOURCE)
        # the mark is scoped to the clip: the manifest is shared by every clip of one track
        self.assertTrue('checkpoint(**{f"avatar_refused_{clip_checkpoint_token}_{idx}": True})' in SOURCE)
        self.assertTrue('str(key).startswith(f"avatar_refused_{clip_checkpoint_token}_")' in SOURCE)

    def test_sung_keyframes_are_checked_for_closeness(self):
        self.assertIn("reanchored = await _music_video_closer_for_singing(", SOURCE)
        fn = next(n for n in TREE.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "_music_video_closer_for_singing")
        calls = [c for c in ast.walk(fn) if isinstance(c, ast.Call) and getattr(c.func, "id", "") == "synth_fn"]
        self.assertEqual(len(calls), 1)  # at most one redraw, images only

    def test_redo_forgets_only_that_scene(self):
        import contextlib, os, tempfile
        with tempfile.TemporaryDirectory() as tmp:
            ns = {"os": os, "re": re, "contextlib": contextlib, "VOCAL_CLIP_ARTIFACT_DIR": tmp}
            _function("_vocal_job_path", ns)
            drop = _function("_drop_vocal_scene_checkpoints", ns)
            clip = "abcdef012345"
            os.makedirs(os.path.join(tmp, "7"))
            for name in ("scene_02_ready", "scene_02_extra", "scene_03_ready"):
                open(os.path.join(tmp, "7", f"{clip}_{name}.mp4"), "wb").write(b"x")
            manifest = {
                "provider_tasks": {f"clip_{clip}_scene_2_kling_avatar_task_id": "a",
                                   f"clip_{clip}_scene_102_extra_kling_v3_task_id": "b",
                                   f"clip_{clip}_scene_3_kling_v3_task_id": "c",
                                   f"clip_{clip}_scene_20_kling_v3_task_id": "d"},
                "completed_stages": [f"clip_{clip}_scene_2_base", f"clip_{clip}_scene_3_base"],
                f"avatar_refused_{clip}_2": True, f"avatar_refused_{clip}_3": True,
            }
            drop(manifest, 7, clip, 2)
            self.assertEqual(sorted(os.listdir(os.path.join(tmp, "7"))), [f"{clip}_scene_03_ready.mp4"])
            self.assertEqual(sorted(manifest["provider_tasks"].values()), ["c", "d"])
            self.assertEqual(manifest["completed_stages"], [f"clip_{clip}_scene_3_base"])
            self.assertNotIn(f"avatar_refused_{clip}_2", manifest)
            self.assertIn(f"avatar_refused_{clip}_3", manifest)

    def test_redo_buttons_match_their_handler(self):
        pattern = re.search(r'_on_music_video_redo_callback, pattern=r"([^"]+)"', SOURCE).group(1)
        self.assertTrue(re.match(pattern, "mvredo:0123456789ab:abcdef012345:3"))
        self.assertIn('remember_kind="vocal_clip_scene_redo"', SOURCE)
        self.assertIn("_cc.block_cost_usd(", SOURCE)

    def test_tiny_face_shot_is_filmed_without_singing(self):
        self.assertTrue('idx not in avatar_refused_indexes\n' in SOURCE)
        self.assertTrue("on_share=lambda share, i=idx + 1: sing_floor(i, share)" in SOURCE)
        self.assertTrue("sing_floor(1, await asyncio.to_thread(_qc_floor.face_share, scene_img_bytes))" in SOURCE)

    def test_refused_avatar_waits_for_the_user(self):
        import asyncio, contextlib
        from types import SimpleNamespace
        sent = []

        class Msg:
            async def reply_text(self, text, reply_markup=None):
                sent.append(reply_markup)

        class Query:
            def __init__(self, data):
                self.data = data
                self.answers = []
            async def answer(self, text=""):
                self.answers.append(text)
            async def edit_message_reply_markup(self, reply_markup=None):
                pass

        ns = {"asyncio": asyncio, "contextlib": contextlib, "InlineKeyboardMarkup": InlineKeyboardMarkup,
              "InlineKeyboardButton": InlineKeyboardButton, "BadRequest": Exception,
              "_VOCAL_AVATAR_RETRY_WAIT": {}, "VOCAL_AVATAR_RETRY_WAIT_S": 5,
              "Update": object, "ContextTypes": SimpleNamespace(DEFAULT_TYPE=object)}
        ask = _function("_ask_vocal_avatar_retry", ns)
        callback = _function("_on_vocal_avatar_retry_callback", ns)

        async def run():
            task = asyncio.create_task(ask(SimpleNamespace(effective_message=Msg()), "abcdef012345", 3, 4))
            await asyncio.sleep(0.01)
            data = sent[0].inline_keyboard[0][0].callback_data
            pattern = re.search(r'_on_vocal_avatar_retry_callback, pattern=r"([^"]+)"', SOURCE).group(1)
            self.assertTrue(re.match(pattern, data))
            await callback(SimpleNamespace(callback_query=Query(data)), None)
            return await task

        self.assertEqual(asyncio.run(run()), "retry")
        ns["VOCAL_AVATAR_RETRY_WAIT_S"] = 0.05
        self.assertEqual(asyncio.run(ask(SimpleNamespace(effective_message=Msg()), "abcdef012345", 1, 4)), "skip")

    def test_segment_confirm_goes_through_semantic_stage(self):
        callback = next(n for n in TREE.body if isinstance(n, ast.AsyncFunctionDef)
                        and n.name == "_on_music_video_segment_callback")
        calls = {c.func.id for c in ast.walk(callback) if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)}
        self.assertIn("_music_video_semantic_stage", calls)
        self.assertNotIn("_prepare_music_video_reference_review", calls)

    def test_semantic_stage_always_ends_in_reference_review(self):
        for name in ("_music_video_semantic_stage", "_music_video_semantic_build"):
            fn = next(n for n in TREE.body if isinstance(n, ast.AsyncFunctionDef) and n.name == name)
            calls = [c.func.id for c in ast.walk(fn) if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)]
            self.assertIn("_prepare_music_video_reference_review", calls, name)


if __name__ == "__main__":
    unittest.main()
