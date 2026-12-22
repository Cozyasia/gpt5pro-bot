import asyncio
import os
import shutil
import subprocess
import tempfile
import unittest

from neyrobot_prod import vocal_scene_engine as engine


class EngineSelectionTest(unittest.TestCase):
    def test_default_is_kling_and_invalid_values_fall_back(self):
        self.assertEqual(engine.vocal_scene_engine({}), engine.DEFAULT_ENGINE)
        self.assertEqual(engine.vocal_scene_engine({"VOCAL_SCENE_ENGINE": "Seedance"}), "seedance")
        self.assertEqual(engine.vocal_scene_engine({"VOCAL_SCENE_ENGINE": "sora"}), engine.DEFAULT_ENGINE)
        self.assertEqual(engine.kling_scene_mode({}), "pro")
        self.assertEqual(engine.kling_scene_mode({"VOCAL_SCENE_KLING_MODE": "std"}), "std")


class LabelTest(unittest.TestCase):
    def test_labels_follow_engine_and_track_source(self):
        self.assertEqual(engine.engine_label({"VOCAL_SCENE_ENGINE": "kling"}), "Kling 3.0")
        self.assertEqual(engine.engine_label({"VOCAL_SCENE_ENGINE": "seedance"}), "Seedance 2.5")
        self.assertEqual(engine.track_label(True), "ваш загруженный трек")
        self.assertEqual(engine.track_label(False), "исходный трек Suno")


class FramingTest(unittest.TestCase):
    def test_lip_sync_scene_gets_frontal_framing_first(self):
        text = engine.kling_scene_prompt("NARRATIVE ACTION SHOT", True)
        self.assertTrue(text.startswith("LIP-SYNC FRAMING"))
        self.assertIn("faces the camera", text)
        self.assertIn("NARRATIVE ACTION SHOT", text)

    def test_scene_without_lip_sync_is_unchanged(self):
        self.assertEqual(engine.kling_scene_prompt("plain", False), "plain")

    def test_framing_survives_provider_trim(self):
        payload = engine.kling_v3_payload(image_url="https://x/f.jpg", prompt=engine.kling_scene_prompt("x" * 5000, True),
                                          scene_seconds=10, aspect="9:16", mode="pro")
        self.assertIn("faces the camera", payload["prompt"])


class AvatarTest(unittest.TestCase):
    def test_avatar_engine_and_label(self):
        self.assertEqual(engine.vocal_scene_engine({"VOCAL_SCENE_ENGINE": "avatar"}), "avatar")
        self.assertEqual(engine.engine_label({"VOCAL_SCENE_ENGINE": "avatar"}), "Kling Avatar")
        self.assertEqual(engine.avatar_mode({}), "pro")

    def test_avatar_payload_requires_https_audio(self):
        payload = engine.avatar_payload(image="https://x/f.jpg", sound_url="https://x/a.mp3", prompt="", mode="pro")
        self.assertEqual(payload["sound_file"], "https://x/a.mp3")
        self.assertIn("lip sync", payload["prompt"])

    def test_avatar_prompt_defaults_to_serious_mood(self):
        text = engine.avatar_prompt("грустная песня о службе, туман на рассвете", "walks through a misty field")
        self.assertIn("no smiling", text)
        self.assertIn("misty field", text)

    def test_avatar_prompt_is_short_english_without_description(self):
        text = engine.avatar_prompt("очень длинное описание " * 200, "SHOT 1 | TYPE: performance | ACTION: sings in a train",
                                    "EMOTION: dramatic, energy medium; no smiling, no grinning, no laughing.")
        self.assertLessEqual(len(text), engine.AVATAR_PROMPT_LIMIT)
        self.assertNotIn("описание", text)
        self.assertIn("sings in a train", text)
        self.assertIn("EMOTION: dramatic", text)

    def test_mood_profile_overrides_keyword_guess(self):
        text = engine.avatar_prompt("весёлый клип", "", "EMOTION: sad, energy low; no smiling, no grinning, no laughing.")
        self.assertIn("EMOTION: sad", text)
        self.assertNotIn("joyful", text)

    def test_story_framing_keeps_lips_closed(self):
        text = engine.kling_scene_prompt("base", True, "", story_singing=True)
        self.assertIn("not singing, lips closed", text)
        self.assertNotIn("LIP-SYNC FRAMING", text)

    def test_no_text_in_kling_and_avatar_requests(self):
        payload = engine.kling_v3_payload(image_url="https://x/i.png", prompt="p", scene_seconds=5, aspect="9:16", mode="pro")
        self.assertIn("subtitles", payload["negative_prompt"])
        self.assertIn("morphing", payload["negative_prompt"])
        self.assertIn("no subtitles", engine.avatar_prompt("", "SHOT 1 | ACTION: sings", ""))

    def test_kling_prompt_carries_mood_first(self):
        text = engine.kling_scene_prompt("base", False, "MOOD: dramatic, energy high.")
        self.assertTrue(text.startswith("MOOD: dramatic"))

    def test_avatar_prompt_allows_joy_when_asked(self):
        text = engine.avatar_prompt("весёлый праздничный клип", "")
        self.assertNotIn("no smiling", text)
        self.assertIn("joyful", text)
        with self.assertRaises(ValueError):
            engine.avatar_payload(image="https://x/f.jpg", sound_url="http://x/a.mp3", prompt="", mode="pro")
        with self.assertRaises(ValueError):
            engine.avatar_payload(image="QUJDREVG", sound_url="https://x/a.mp3", prompt="", mode="pro")

    def test_avatar_known_task_is_polled_not_recreated(self):
        async def create_and_poll(creates, on_task_id=None):
            raise AssertionError("must not create again")

        async def poll_existing(task_id):
            return task_id

        out = asyncio.run(engine.generate_avatar_scene(
            create_and_poll=create_and_poll, poll_existing=poll_existing, create_path="/p",
            image_url="https://x/f.jpg", sound_url="https://x/a.mp3", prompt="", mode="pro", existing_task_id="t-1",
        ))
        self.assertEqual(out, "t-1")

    def test_avatar_new_scene_one_create(self):
        calls = []

        async def create_and_poll(creates, on_task_id=None):
            calls.append(creates)
            return b"v"

        async def poll_existing(task_id):
            raise AssertionError

        asyncio.run(engine.generate_avatar_scene(
            create_and_poll=create_and_poll, poll_existing=poll_existing, create_path="/p",
            image_url="https://x/f.jpg", sound_url="https://x/a.mp3", prompt="", mode="pro",
        ))
        self.assertEqual(len(calls), 1)


class PayloadTest(unittest.TestCase):
    def test_billed_seconds_round_up_to_allowed_lengths(self):
        self.assertEqual([engine.kling_billed_seconds(s) for s in (2, 5, 5.4, 7, 10)], [5, 5, 10, 10, 10])
        with self.assertRaises(ValueError):
            engine.kling_billed_seconds(11)

    def test_payload_uses_kling_v3_without_sound(self):
        payload = engine.kling_v3_payload(
            image_url="https://x/frame.jpg", prompt="scene", scene_seconds=8, aspect="9:16", mode="pro",
        )
        self.assertEqual(payload["model_name"], "kling-v3")
        self.assertEqual(payload["duration"], "10")
        self.assertEqual(payload["sound"], "off")
        self.assertEqual(payload["mode"], "pro")

    def test_non_https_image_is_rejected(self):
        with self.assertRaises(ValueError):
            engine.kling_v3_payload(image_url="data:image/png;base64,AA", prompt="p", scene_seconds=5, aspect="9:16", mode="pro")


class GenerateTest(unittest.TestCase):
    def test_new_scene_makes_exactly_one_create_request(self):
        calls = []

        async def create_and_poll(creates, on_task_id=None):
            calls.append(creates)
            on_task_id("task-1")
            return b"video"

        async def poll_existing(task_id):
            raise AssertionError("must not poll without a task id")

        seen = []
        result = asyncio.run(engine.generate_kling_scene(
            create_and_poll=create_and_poll, poll_existing=poll_existing, create_path="/kling/v1/videos/image2video",
            image_url="https://x/f.jpg", prompt="p", scene_seconds=10, aspect="9:16", mode="pro",
            on_task_id=seen.append,
        ))
        self.assertEqual(result, b"video")
        self.assertEqual(len(calls), 1)
        self.assertEqual(len(calls[0]), 1)
        self.assertEqual(seen, ["task-1"])

    def test_known_task_is_polled_never_recreated(self):
        async def create_and_poll(creates, on_task_id=None):
            raise AssertionError("a known task must not be created again")

        async def poll_existing(task_id):
            return f"polled:{task_id}"

        result = asyncio.run(engine.generate_kling_scene(
            create_and_poll=create_and_poll, poll_existing=poll_existing, create_path="/p",
            image_url="https://x/f.jpg", prompt="p", scene_seconds=10, aspect="9:16", mode="pro",
            existing_task_id="task-9",
        ))
        self.assertEqual(result, "polled:task-9")


@unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg not installed")
class TrimTest(unittest.TestCase):
    def test_trim_cuts_to_exact_length(self):
        with tempfile.TemporaryDirectory() as td:
            src, dst = os.path.join(td, "s.mp4"), os.path.join(td, "d.mp4")
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=180x320:rate=24",
                            "-t", "10", "-pix_fmt", "yuv420p", src], check=True)
            engine.trim_video_file(src, dst, 7)
            out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", dst],
                                 check=True, capture_output=True, text=True).stdout
            self.assertAlmostEqual(float(out), 7.0, delta=0.1)


if __name__ == "__main__":
    unittest.main()
