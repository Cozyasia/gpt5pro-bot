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

    def test_photo_description_uses_the_runtime_vision_route(self):
        import asyncio, base64
        seen = {}

        async def fake_vision(text, b64, mime):
            seen.update(text=text, mime=mime, size=len(base64.b64decode(b64)))
            return '{"clothing": "police uniform", "role_hint": "police officer", "age": "30", "setting": "studio", "mood": "calm"}'

        ns = {"base64": base64, "ask_openai_vision": fake_vision}
        request = _function("_music_video_hero_profile_request", ns)
        hero = asyncio.run(request(b"\xff\xd8\xff" + b"x" * 10))
        self.assertEqual(hero["role_hint"], "police officer")
        self.assertEqual(seen["mime"], "image/jpeg")
        self.assertIn("Do not identify", seen["text"])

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
