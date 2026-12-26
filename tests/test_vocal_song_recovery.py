import ast
import asyncio
import contextlib
import hashlib
import math
import os
from pathlib import Path
import re
import shutil
import tempfile
import time
from types import SimpleNamespace
import unittest
import unittest.mock
import uuid


MAIN = Path(__file__).resolve().parents[1] / "main.py"


def load_recovery(root):
    names = {
        "_vocal_artifact_path", "_prune_vocal_artifacts", "_save_vocal_artifact",
        "_save_vocal_artifact_file", "_load_vocal_artifact_path", "_load_vocal_artifact",
        "_write_video_segment_file", "_photo_clip_target_duration", "_vocal_clip_provider_cost_usd",
        "_music_video_split_briefs", "_vocal_song_kb", "_start_vocal_clip", "_on_vocal_artifact_callback",
        "_vocal_clip_lipsync_provider", "_vocal_clip_reserve_usd", "_format_music_video_timecode",
    }
    nodes = [
        node for node in ast.parse(MAIN.read_text(encoding="utf-8")).body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in names
    ]
    env = {
        "math": math, "os": os, "re": re, "uuid": uuid, "time": time, "contextlib": contextlib, "shutil": shutil,
        "asyncio": asyncio, "hashlib": hashlib, "tempfile": tempfile,
        "VOCAL_CLIP_ARTIFACT_DIR": str(root),
        "PHOTO_CLIP_DEFAULT_DURATION_S": 15, "PHOTO_CLIP_MAX_DURATION_S": 90,
        "PHOTO_CLIP_SCENE_SECONDS": 10, "PHOTO_CLIP_MAX_SCENES": 9,
        "FACESWAP_FACE_DETECTION_ENABLED": False,
        "SUNO_ENABLED": True, "SUNO_API_KEY": "test-key",
        "VOCAL_CLIP_KLING_MAX_WAIT_S": 1200,
        "FFMPEG_MUX_TIMEOUT_S": 180,
        "SUNO_COST_USD": 0.20,
        "SEEDANCE_COST_PER_SECOND_USD": 0.10,
        "VOCAL_CLIP_KLING_LIPSYNC_COST_USD": 0.056,
        "COMET_API_KEY": "test-key", "COMET_BASE_URL": "https://api.test",
        "SEEDANCE_MODEL": "seedance-test", "SEEDANCE_MODEL_FALLBACKS": [],
        "SEEDANCE_CREATE_PATH": "/v1/videos",
        "ChatAction": SimpleNamespace(RECORD_VIDEO="record_video"),
        "InlineKeyboardButton": lambda text, callback_data: SimpleNamespace(text=text, callback_data=callback_data),
        "InlineKeyboardMarkup": lambda rows: SimpleNamespace(rows=rows),
        "Update": object, "ContextTypes": SimpleNamespace(DEFAULT_TYPE=object),
        "BadRequest": type("BadRequest", (Exception,), {}),
        "_vocal_clip_background_jobs": set(),
        "_music_video_finalize_semaphore": asyncio.Semaphore(1),
        "_music_video_progress_event": asyncio.Event,
        "_music_video_progress_task": asyncio.create_task,
        "_vocal_clip_role_plan": lambda *_: {"mode": "solo"},
        "log": SimpleNamespace(exception=lambda *args: None, warning=lambda *args: None, info=lambda *args: None),
        "SeedancePolicyRejection": type("SeedancePolicyRejection", (Exception,), {}),
    }
    exec(compile(ast.fix_missing_locations(ast.Module(body=nodes, type_ignores=[])), str(MAIN), "exec"), env)
    return env


class VocalSongRecoveryTests(unittest.TestCase):
    def test_failed_video_can_be_sent_from_saved_file_only_by_its_owner(self):
        with tempfile.TemporaryDirectory() as root:
            env = load_recovery(root)
            token = "abcdef123456"
            env["_save_vocal_artifact"](42, token, "video", b"\x00\x00\x00\x18ftyp" + b"v" * 4096)
            sent, messages = [], []

            async def answer(*_args):
                pass

            async def reply_text(message, **_kwargs):
                messages.append(message)

            async def send_video(_update, path, _caption):
                sent.append(Path(path).read_bytes())

            env["_reply_video_file"] = send_video
            context = SimpleNamespace(user_data={})
            def update_for(user):
                return SimpleNamespace(callback_query=SimpleNamespace(
                    data=f"mvfile:video:{token}", from_user=SimpleNamespace(id=user),
                    message=SimpleNamespace(reply_text=reply_text), answer=answer,
                ))

            asyncio.run(env["_on_vocal_artifact_callback"](update_for(43), context))
            self.assertEqual([], sent)
            asyncio.run(env["_on_vocal_artifact_callback"](update_for(42), context))
            self.assertEqual(1, len(sent))
            self.assertFalse(Path(env["_vocal_artifact_path"](42, token, "video")).exists())

    def test_full_song_is_persisted_per_user_and_not_shared(self):
        with tempfile.TemporaryDirectory() as root:
            env = load_recovery(root)
            token, data = "abcdef012345", b"ID3" + b"x" * 4096
            env["_save_vocal_artifact"](42, token, "audio", data)
            self.assertEqual(data, env["_load_vocal_artifact"](42, token, "audio"))
            self.assertIsNone(env["_load_vocal_artifact"](43, token, "audio"))
            with self.assertRaises(ValueError):
                env["_vocal_artifact_path"](42, "../../outside", "audio")
            path = env["_vocal_artifact_path"](42, token, "audio")
            old = time.time() - 8 * 86400
            os.utime(path, (old, old))
            self.assertIsNone(env["_load_vocal_artifact"](42, token, "audio"))

    def test_selected_song_skips_new_suno_generation(self):
        with tempfile.TemporaryDirectory() as root:
            env = load_recovery(root)
            token = "123456abcdef"
            env["_save_vocal_artifact"](42, token, "audio", b"ID3" + b"s" * 4096)
            messages, billed, provider_calls = [], [], []

            async def reply_text(message, **kwargs):
                messages.append(message)

            async def try_pay(*args, **kwargs):
                billed.append(await args[5]())

            async def suno(*_args, **_kwargs):
                provider_calls.append("suno")
                return None

            async def seedance(*_args, **_kwargs):
                provider_calls.append("seedance")
                return b"\x00\x00\x00\x18ftyp" + b"v" * 4096

            async def result(*_args):
                provider_calls.append("sent")

            async def immediate_thread(fn, *args, **kwargs):
                return fn(*args, **kwargs)

            env.update({
                "_try_pay_then_do": try_pay, "_run_suno_music_result_bytes": suno,
                "_trim_audio_for_vocal_clip": lambda audio, duration, start=0.0: asyncio.sleep(0, result=audio),
                "_extract_audio_segment_bytes": lambda *_: asyncio.sleep(0, result=b"ID3" + b"m" * 1024),
                "_upload_bytes_to_telegram_file_url": lambda *_: asyncio.sleep(0, result="https://example.test/a.mp3"),
                "_provider_input_url_from_bytes": lambda *_: "https://example.test/provider-input.mp3",
                "_vocal_scene_role_prompt": lambda *_: "scene",
                "_music_video_identity_pack": lambda *_: {"face_front": b"front", "face_3q": b"3q", "body_full": b"body", "scene_reference": b"scene"},
                "_run_comet_music_video_identity_keyframe": lambda *_: asyncio.sleep(0, result=b"keyframe"),
                "_music_video_aspect": lambda *_: "9:16",
                "seedance_generate": seedance,
                "_concat_video_segment_files_sync": lambda paths, _duration, out: (Path(out).write_bytes(b"joined") and out),
                "_normalize_vocal_clip_vertical_file_sync": lambda _video, _duration, out, aspect_ratio="9:16": (Path(out).write_bytes(b"vertical") and out),
                "_mux_video_audio_files_sync": lambda _v, _a, _d, out, **_kw: (Path(out).write_bytes(b"\x00\x00\x00\x18ftyp" + b"m" * 4096) and out),
                "_reply_video_file": result,
                "asyncio": SimpleNamespace(to_thread=immediate_thread, wait_for=asyncio.wait_for, Event=asyncio.Event, create_task=asyncio.create_task, TimeoutError=asyncio.TimeoutError, CancelledError=asyncio.CancelledError),
            })
            update = SimpleNamespace(
                effective_message=SimpleNamespace(reply_text=reply_text),
                effective_user=SimpleNamespace(id=42),
                effective_chat=SimpleNamespace(id=42),
            )
            context = SimpleNamespace(
                user_data={"vocal_source_token": token},
                bot=SimpleNamespace(send_chat_action=lambda *_: asyncio.sleep(0)),
            )
            env["_resolve_vocal_clip_mood"] = lambda *_a, **_k: asyncio.sleep(
                0, result=SimpleNamespace(label_ru="спокойное", energy="средняя"))
            # This test covers the Seedance scene engine explicitly; the default engine is chosen per service.
            env["_ffmpeg_exe"] = lambda: "ffmpeg"
            env["_music_video_redo_kb"] = lambda *_a, **_k: None
            # Fake MP4 bytes cannot pass ffprobe; media validation has its own tests.
            with unittest.mock.patch.dict(os.environ, {"VOCAL_SCENE_ENGINE": "seedance"}), \
                    unittest.mock.patch("neyrobot_prod.vocal_scene_validation.validate_scene_sequence"), \
                    unittest.mock.patch("neyrobot_prod.vocal_scene_validation.validate_duration"):
                asyncio.run(env["_start_vocal_clip"](update, context, b"photo", "Я пою, 10 секунд"))
            self.assertEqual([True], billed)
            self.assertEqual(["seedance", "sent"], provider_calls)
            self.assertNotIn("vocal_source_token", context.user_data)

    def test_full_suno_song_survives_failed_video_upload_without_new_provider_call(self):
        with tempfile.TemporaryDirectory() as root:
            env = load_recovery(root)
            full_song = b"ID3" + b"original-vocal-" * 400
            events, messages, billed = [], [], []

            async def reply_text(message, **kwargs):
                messages.append((message, kwargs))

            async def suno(*_args, **_kwargs):
                events.append("suno")
                return full_song

            async def send_song(_message, data, _token):
                self.assertEqual(full_song, data)
                events.append("full-song")

            async def scene(*_args, **_kwargs):
                events.append("kling")
                return b"\x00\x00\x00\x18ftyp" + b"v" * 4096

            async def failed_send(*_args):
                events.append("video-upload")
                raise TimeoutError("Telegram upload timed out")

            async def try_pay(*args, **kwargs):
                billed.append(await args[5]())

            async def immediate_thread(fn, *args, **kwargs):
                return fn(*args, **kwargs)

            env.update({
                "_try_pay_then_do": try_pay, "_run_suno_music_result_bytes": suno,
                "_send_vocal_song_file": send_song,
                "_trim_audio_for_vocal_clip": lambda audio, duration, start=0.0: asyncio.sleep(0, result=audio[:2048]),
                "_extract_audio_segment_bytes": lambda *_: asyncio.sleep(0, result=b"ID3" + b"x" * 1024),
                "_upload_bytes_to_telegram_file_url": lambda *_: asyncio.sleep(0, result="https://example.test/a.mp3"),
                "_provider_input_url_from_bytes": lambda *_: "https://example.test/provider-input.mp3",
                "_vocal_scene_role_prompt": lambda *_: "scene",
                "_music_video_identity_pack": lambda *_: {"face_front": b"front", "face_3q": b"3q", "body_full": b"body", "scene_reference": b"scene"},
                "_run_comet_music_video_identity_keyframe": lambda *_: asyncio.sleep(0, result=b"keyframe"),
                "_music_video_aspect": lambda *_: "9:16",
                "_run_kling_photo_clip_result": scene,
                "_concat_video_segments_sync": lambda segs, *_: segs[0],
                "_mux_video_audio_sync": lambda *_: b"\x00\x00\x00\x18ftyp" + b"m" * 4096,
                "_reply_video_file": failed_send,
                "asyncio": SimpleNamespace(to_thread=immediate_thread, wait_for=asyncio.wait_for, Event=asyncio.Event, create_task=asyncio.create_task, TimeoutError=asyncio.TimeoutError, CancelledError=asyncio.CancelledError),
                "InlineKeyboardButton": lambda text, callback_data: SimpleNamespace(text=text, callback_data=callback_data),
                "InlineKeyboardMarkup": lambda rows: SimpleNamespace(rows=rows),
            })
            update = SimpleNamespace(
                effective_message=SimpleNamespace(reply_text=reply_text),
                effective_user=SimpleNamespace(id=42),
                effective_chat=SimpleNamespace(id=42),
            )
            context = SimpleNamespace(
                user_data={},
                bot=SimpleNamespace(send_chat_action=lambda *_: asyncio.sleep(0)),
            )
            asyncio.run(env["_start_vocal_clip"](update, context, b"photo", "Я пою, 10 секунд"))
            self.assertEqual([True], billed, "completed Suno is charged before the audio-review gate")
            self.assertEqual(["suno", "full-song"], events)
            audio_files = list((Path(root) / "42").glob("*_audio.mp3"))
            video_files = list((Path(root) / "42").glob("*_video.mp4"))
            self.assertEqual(1, len(audio_files))
            self.assertEqual(full_song, audio_files[0].read_bytes())
            self.assertEqual(0, len(video_files))
            approval_message = next(kwargs for _msg, kwargs in reversed(messages) if "reply_markup" in kwargs)
            approval_buttons = [b.callback_data for row in approval_message["reply_markup"].rows for b in row]
            self.assertTrue(any(data.startswith("mvfile:approveaudio:") for data in approval_buttons))
            self.assertTrue(any(data.startswith("mvfile:regenaudio:") for data in approval_buttons))
            self.assertFalse(any(data.startswith("mvfile:video:") for data in approval_buttons))


if __name__ == "__main__":
    unittest.main()
