import ast
import __future__
import asyncio
import logging
import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import neyrobot_prod.heygen_lipsync as heygen


class SceneIntegrationTests(unittest.IsolatedAsyncioTestCase):
    def test_provider_default_is_limited_to_staging(self):
        tree = ast.parse((Path(__file__).resolve().parents[1] / "main.py").read_text())
        node = next(n for n in tree.body if isinstance(n, ast.FunctionDef)
                    and n.name == "_vocal_clip_lipsync_provider")
        ns = {"os": os}
        exec(compile(ast.Module(body=[node], type_ignores=[]), "main.py", "exec"), ns)
        with patch.dict(os.environ, {"RENDER_SERVICE_NAME": "neyronix-bot-staging"}, clear=True):
            self.assertEqual(ns[node.name](), "heygen")
            os.environ["VOCAL_CLIP_LIPSYNC_PROVIDER"] = "kling"
            self.assertEqual(ns[node.name](), "kling")
        with patch.dict(os.environ, {"RENDER_SERVICE_NAME": "production"}, clear=True):
            self.assertEqual(ns[node.name](), "kling")

    async def test_precision_replaces_only_approved_interval(self):
        tree = ast.parse((Path(__file__).resolve().parents[1] / "main.py").read_text())
        node = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef)
                    and n.name == "_apply_kling_lipsync_to_scene_file")
        captured = []
        def extract(path, start, duration, output):
            captured.append(("extract", start, duration))
            return output
        def replace(path, synced, start, end, duration, output):
            captured.append(("replace", start, end, duration))
            return output
        async def driver(*args, **kwargs):
            return b"audio"
        response = SimpleNamespace(is_error=False, content=b"0000ftyp" + b"x" * 600)
        client = MagicMock()
        client.__aenter__ = AsyncMock(return_value=SimpleNamespace(get=AsyncMock(return_value=response)))
        client.__aexit__ = AsyncMock(return_value=False)
        fake_httpx = SimpleNamespace(AsyncClient=MagicMock(return_value=client))
        ns = dict(asyncio=asyncio, os=os, Path=Path, httpx=fake_httpx,
                  log=logging.getLogger(__name__), VOCAL_CLIP_KLING_MAX_WAIT_S=60,
                  _ffmpeg_exe=lambda: "ffmpeg",
                  _extract_video_interval_file_sync=extract,
                  _replace_video_interval_file_sync=replace,
                  _provider_input_url_from_file=lambda *_: "https://example.test/video",
                  _provider_input_url_from_bytes=lambda *_: "https://example.test/audio",
                  _extract_audio_segment_bytes=AsyncMock(return_value=b"audio"),
                  _prepare_vocal_lipsync_driver_audio=driver,
                  _write_video_segment_file=lambda *_: "/tmp/synced.mp4")
        exec(compile(ast.Module(body=[node], type_ignores=[]), "main.py", "exec", flags=__future__.annotations.compiler_flag), ns)
        contract = SimpleNamespace(has_lip_sync=True, index=2, start_s=10, duration_s=10,
                                   lip_sync_start_s=12, lip_sync_end_s=18)
        with patch.object(heygen, "attach_scene_audio", return_value="/tmp/with_audio.mp4") as attach, \
             patch.object(heygen, "run_heygen_lipsync", AsyncMock(return_value="https://example.test/out")) as run, \
             patch.dict(os.environ, {"HEYGEN_API_KEY":"test"}):
            result = await ns[node.name](None, None, b"source", "/tmp/input.mp4", contract, "/tmp",
                                        provider="heygen", request_key="clip:2")
        self.assertTrue(result.endswith("scene_02_lipsynced.mp4"))
        self.assertEqual(captured, [("extract", 2.0, 6.0), ("replace", 2.0, 8.0, 10.0)])
        self.assertEqual(run.await_args.kwargs["request_key"], "clip:2")
        self.assertEqual(attach.call_args.args[1], b"audio")
