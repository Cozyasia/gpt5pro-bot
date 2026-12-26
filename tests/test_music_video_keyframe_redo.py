"""Redraw of the clip's start keyframe: paid once per tap, old buttons stay valid until success."""
import ast
import asyncio
import contextlib
import itertools
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

MAIN = Path(__file__).resolve().parents[1] / "main.py"
NAMES = {"MUSIC_VIDEO_KEYFRAME_MAX_REDOS", "_music_video_reference_kb", "_redo_music_video_reference_keyframe"}


class Button:
    def __init__(self, text, callback_data=None):
        self.text, self.callback_data = text, callback_data


class Markup:
    def __init__(self, rows):
        self.inline_keyboard = rows


def _load(keyframe_result):
    tree = ast.parse(MAIN.read_text(encoding="utf-8"))
    nodes = [n for n in tree.body
             if (isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name in NAMES)
             or (isinstance(n, ast.Assign) and any(getattr(t, "id", "") in NAMES for t in n.targets))]
    tokens = itertools.count(0xabc000000000)
    calls = {"draw": 0, "pay": 0}

    async def draw(*args):
        calls["draw"] += 1
        if isinstance(keyframe_result, Exception):
            raise keyframe_result
        return keyframe_result

    async def pay(update, context, user_id, engine, cost, coro, **kwargs):
        calls["pay"] += 1
        await coro()

    env = {
        "Update": object, "ContextTypes": SimpleNamespace(DEFAULT_TYPE=object),
        "InlineKeyboardButton": Button, "InlineKeyboardMarkup": Markup,
        "InputFile": lambda data, filename=None: data,
        "uuid": SimpleNamespace(uuid4=lambda: SimpleNamespace(hex=f"{next(tokens):012x}")),
        "time": time, "contextlib": contextlib, "asyncio": asyncio,
        "_music_video_fit_keyframe": lambda image, _aspect: image,
        "log": SimpleNamespace(exception=lambda *a, **k: None),
        "_run_comet_music_video_identity_keyframe": draw,
        "_try_pay_then_do": pay, "AI_SELFIE_UNIT_COST_USD": 0.2,
    }
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(MAIN), "exec"), env)
    return env, calls


class Msg:
    def __init__(self):
        self.photos, self.texts = [], []

    async def reply_text(self, text, **kw):
        self.texts.append(text)

    async def reply_photo(self, photo=None, caption=None, reply_markup=None):
        self.photos.append((photo, reply_markup))


def _update(msg):
    async def answer(*a, **k):
        return None

    async def edit(**k):
        return None

    query = SimpleNamespace(from_user=SimpleNamespace(id=7), message=msg, answer=answer, edit_message_reply_markup=edit)
    return SimpleNamespace(callback_query=query)


def _review():
    return {"token": "a" * 12, "keyframe": b"old", "redo_count": 0, "first_scene": "scene",
            "refs": {k: b"x" for k in ("face_front", "face_3q", "body_full", "scene_reference")},
            "scene_plan": SimpleNamespace(aspect="9:16", scenes=[SimpleNamespace(action="walks", has_lip_sync=False)])}


class KeyframeRedoTest(unittest.TestCase):
    def test_redo_replaces_keyframe_and_token(self):
        env, calls = _load(b"new")
        msg, context = Msg(), SimpleNamespace(user_data={})
        context.user_data["music_video_reference_review"] = _review()
        asyncio.run(env["_redo_music_video_reference_keyframe"](_update(msg), context, context.user_data["music_video_reference_review"]))
        review = context.user_data["music_video_reference_review"]
        self.assertEqual(review["keyframe"], b"new")
        self.assertNotEqual(review["token"], "a" * 12)
        self.assertEqual(review["redo_count"], 1)
        self.assertEqual(calls, {"draw": 1, "pay": 1})
        buttons = [b.callback_data for row in msg.photos[0][1].inline_keyboard for b in row]
        self.assertIn(f"mvref:redo:{review['token']}", buttons)

    def test_double_tap_does_not_pay_twice(self):
        env, calls = _load(b"new")
        msg, context = Msg(), SimpleNamespace(user_data={})
        review = _review()
        review["redrawing_since"] = time.time()
        context.user_data["music_video_reference_review"] = review
        asyncio.run(env["_redo_music_video_reference_keyframe"](_update(msg), context, review))
        self.assertEqual(calls, {"draw": 0, "pay": 0})

    def test_failure_keeps_old_keyframe_and_buttons(self):
        env, calls = _load(RuntimeError("provider down"))
        msg, context = Msg(), SimpleNamespace(user_data={})
        context.user_data["music_video_reference_review"] = _review()
        asyncio.run(env["_redo_music_video_reference_keyframe"](_update(msg), context, context.user_data["music_video_reference_review"]))
        review = context.user_data["music_video_reference_review"]
        self.assertEqual((review["token"], review["keyframe"]), ("a" * 12, b"old"))
        self.assertNotIn("redrawing_since", review)
        self.assertIn("Предыдущий вариант остаётся в силе", msg.texts[-1])

    def test_limit_hides_redo_button(self):
        env, _ = _load(b"new")
        limit = env["MUSIC_VIDEO_KEYFRAME_MAX_REDOS"]
        buttons = [b.callback_data for row in env["_music_video_reference_kb"]("t" * 12, limit).inline_keyboard for b in row]
        self.assertFalse(any(b.startswith("mvref:redo") for b in buttons))


if __name__ == "__main__":
    unittest.main()
