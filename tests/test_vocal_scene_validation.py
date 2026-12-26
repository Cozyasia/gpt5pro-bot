import ast
import contextlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import unittest
import logging

from neyrobot_prod.vocal_scene_validation import validate_duration, validate_scene_sequence


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
class VocalSceneValidationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.paths = []
        for color in ("red", "green", "blue"):
            path = self.root / (color + ".mp4")
            subprocess.run([
                "ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                f"color={color}:s=160x288:r=24:d=2", "-an",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path),
            ], check=True)
            self.paths.append(path)

    def test_distinct_scenes_and_repeated_scene(self):
        validate_scene_sequence(self.paths, [2, 2, 2])
        with self.assertRaisesRegex(RuntimeError, "Scenes 1 and 2 are duplicates"):
            validate_scene_sequence([self.paths[0], self.paths[0], self.paths[2]], [2, 2, 2])

    def test_short_video_is_rejected(self):
        with self.assertRaisesRegex(RuntimeError, "duration"):
            validate_duration(self.paths[0], 6, exact=True)

    def test_vocal_mux_cannot_loop_short_video(self):
        tree = ast.parse((Path(__file__).resolve().parents[1] / "main.py").read_text())
        node = next(n for n in tree.body if isinstance(n, ast.FunctionDef)
                    and n.name == "_mux_video_audio_files_sync")
        ns = dict(os=os, time=time, subprocess=subprocess, contextlib=contextlib,
                  tempfile=tempfile, log=logging.getLogger(__name__), _ffmpeg_exe=lambda: "ffmpeg",
                  PHOTO_CLIP_MAX_DURATION_S=90, PHOTO_CLIP_DEFAULT_DURATION_S=15,
                  FFMPEG_MUX_TIMEOUT_S=180, FFMPEG_MUX_MAX_MB=45, FFMPEG_MUX_COPY_FIRST=True,
                  FFMPEG_MUX_AUDIO_BITRATE="128k", FFMPEG_MUX_MAX_LONG_EDGE=2160,
                  FFMPEG_MUX_FPS=24, FFMPEG_MUX_REENCODE_PRESET="fast", FFMPEG_MUX_THREADS=2)
        exec(compile(ast.Module(body=[node], type_ignores=[]), "main.py", "exec"), ns)
        audio = self.root / "audio.m4a"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                        "sine=frequency=440:duration=6", "-c:a", "aac", str(audio)], check=True)
        output = self.root / "final.mp4"
        result = ns[node.name](str(self.paths[0]), str(audio), 6, str(output), allow_video_loop=False)
        self.assertTrue(result)
        with self.assertRaisesRegex(RuntimeError, "duration"):
            validate_duration(output, 6, exact=True)
