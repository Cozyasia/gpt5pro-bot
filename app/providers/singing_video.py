from __future__ import annotations

import asyncio
import contextlib
import hashlib
import hmac
import math
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any
from urllib.parse import quote

from app.providers.base import CostEstimate, ProviderCapabilities, ProviderRequest, ProviderResult
from neyrobot_prod.singing_clip_audio import extract_suno_excerpt
from neyrobot_prod.singing_clip_assembly import assemble_singing_clip


_DURATIONS = {10, 15, 30, 60}


def provider_input_signature(secret: str, task_id: str, filename: str, expires: int) -> str:
    message = f"{task_id}:{filename}:{int(expires)}".encode("utf-8")
    return hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()


def _scene_lengths(duration_s: int) -> list[int]:
    if duration_s not in _DURATIONS:
        raise ValueError("Выберите длительность 10, 15, 30 или 60 секунд")
    if duration_s == 10:
        return [10]
    result: list[int] = []
    remaining = duration_s
    while remaining > 10:
        result.append(8)
        remaining -= 8
    if remaining:
        result.append(remaining)
    if any(not 4 <= item <= 10 for item in result):
        raise ValueError("Не удалось разбить клип на поддерживаемые сцены")
    return result


def _extract_master_excerpt(source_path: str, output_path: str, start_s: float, duration_s: int) -> str:
    """Keep a high-quality stereo master for the final MP4 soundtrack."""
    source = Path(source_path)
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-nostdin", "-y", "-i", str(source),
            "-ss", f"{start_s:.3f}", "-t", str(duration_s), "-vn",
            "-ac", "2", "-ar", "44100", "-c:a", "pcm_s16le", str(output),
        ],
        check=True,
        capture_output=True,
        timeout=120,
    )
    if not output.is_file() or output.stat().st_size < 512:
        raise RuntimeError("Не удалось подготовить аудиодорожку выбранного фрагмента")
    return str(output)


class SingingVideoProvider:
    """Web portrait + selected source-audio excerpt -> Seedance/Kling MP4."""

    def __init__(
        self,
        video_client: Any,
        model_allowlist: tuple[str, ...],
        *,
        enabled: bool,
        media_secret: str,
        public_api_url: str,
        credits_per_stage: int = 45,
        provider_name: str = "seedance-kling-vocal-video",
    ):
        self.video_client = video_client
        self.model_allowlist = frozenset(item.strip() for item in model_allowlist if item.strip())
        self.enabled = bool(enabled)
        self.media_secret = media_secret.strip()
        self.public_api_url = public_api_url.rstrip("/")
        self.credits_per_stage = max(1, int(credits_per_stage))
        self.provider_name = provider_name

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            frozenset({"video", "image-to-video", "audio-driven-lip-sync", "music-video"}),
            self.provider_name,
        )

    @property
    def available(self) -> bool:
        kling_enabled = os.getenv("KLING_LIPSYNC_ENABLED", "1").strip().lower() not in {
            "0", "false", "no", "off",
        }
        return (
            self.enabled
            and kling_enabled
            and bool(self.media_secret)
            and self.public_api_url.startswith("https://")
            and bool(getattr(self.video_client, "available", False))
            and "seedance-2-5" in self.model_allowlist
        )

    @staticmethod
    def _values(payload: dict[str, Any]) -> tuple[str, int, float]:
        try:
            duration_s = int(payload.get("seconds") or 15)
            start_s = float(payload.get("start_seconds") or 0)
        except (TypeError, ValueError) as exc:
            raise ValueError("Укажите начало и длительность музыкального фрагмента") from exc
        model = str(payload.get("provider_model") or "seedance-2-5").strip()
        if duration_s not in _DURATIONS:
            raise ValueError("Поддерживаются клипы длительностью 10, 15, 30 или 60 секунд")
        if not math.isfinite(start_s) or start_s < 0:
            raise ValueError("Начало аудиофрагмента должно быть неотрицательным")
        return model, duration_s, start_s

    def estimate_cost(self, request: ProviderRequest) -> CostEstimate:
        model, duration_s, _ = self._values(request.payload)
        if model not in self.model_allowlist:
            raise ValueError("Seedance не включён в Web-конвейер вокального клипа")
        stage_count = len(_scene_lengths(duration_s))
        # Every scene requires one Seedance render and one mandatory Kling lip-sync.
        return CostEstimate(self.credits_per_stage * stage_count * 2, self.provider_name)

    def create(self, request: ProviderRequest) -> ProviderResult:
        if not self.available:
            raise RuntimeError("Web-конвейер вокального клипа не настроен")
        model, duration_s, start_s = self._values(request.payload)
        if model not in self.model_allowlist:
            raise ValueError("Seedance-модель не разрешена для Web-видеоклипа")

        image_value = str(request.payload.get("reference_path") or "").strip()
        audio_value = str(request.payload.get("audio_path") or "").strip()
        output_value = str(request.payload.get("output_path") or "").strip()
        if not image_value or not audio_value or not output_value:
            raise RuntimeError("Фото, исходный трек или путь результата недоступны")
        image_path = Path(image_value)
        audio_path = Path(audio_value)
        output_path = Path(output_value)
        task_id = str(request.payload.get("provider_task_id") or "")
        base_url = self.public_api_url
        if not image_path.is_file() or not audio_path.is_file():
            raise RuntimeError("Фото, исходный трек или путь результата недоступны")
        if not re.fullmatch(r"[0-9a-f-]{36}", task_id) or not base_url.startswith("https://"):
            raise ValueError("Невозможно безопасно передать выбранный аудиофрагмент провайдеру")

        data_dir = Path(os.getenv("DATA_DIR", "/tmp/neyronix-data")).resolve()
        input_dir = (data_dir / "music-video-input" / task_id).resolve()
        if data_dir not in input_dir.parents:
            raise ValueError("Некорректный путь временного аудио")
        input_dir.mkdir(parents=True, exist_ok=True)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        full_excerpt = input_dir / "selected_excerpt.wav"
        master_excerpt = input_dir / "selected_excerpt_master.wav"
        scene_lengths = _scene_lengths(duration_s)
        scene_paths: list[str] = []
        intermediate_video_paths: list[Path] = []
        try:
            extract_suno_excerpt(
                str(audio_path), str(full_excerpt), start_s=start_s,
                end_s=start_s + duration_s,
            )
            _extract_master_excerpt(str(audio_path), str(master_excerpt), start_s, duration_s)
            offset = 0.0
            if not callable(getattr(self.video_client, "generate", None)):
                raise RuntimeError("Seedance-видеопровайдер недоступен")

            for index, scene_seconds in enumerate(scene_lengths):
                scene_prompt = (
                    "Create mute base footage for an audio-driven singing music video. "
                    "Use the supplied portrait as the same single performer. Natural, subtle singing performance; "
                    "neutral mouth is acceptable because Kling will add audio-driven lip-sync. "
                    "No generated lyrics, dialogue, subtitles, or extra people. Preserve identity and wardrobe. "
                    f"User direction: {str(request.payload.get('prompt') or '').strip()} "
                    f"Scene {index + 1} of {len(scene_lengths)}; vertical 9:16; about {scene_seconds} seconds."
                )
                scene = self.video_client.generate(
                    model=model,
                    prompt=scene_prompt,
                    input_reference_path=str(image_path),
                    mime_type=str(request.payload.get("mime_type") or "image/jpeg"),
                    seconds=scene_seconds,
                    size="720x1280",
                    output_path=None,
                )
                video_url = str(scene.get("video_url") or "").strip()
                if not video_url.startswith("https://"):
                    raise RuntimeError(f"Seedance не вернул готовую сцену {index + 1}")

                audio_name = f"audio_{index + 1}.wav"
                scene_audio = input_dir / audio_name
                extract_suno_excerpt(
                    str(full_excerpt), str(scene_audio), start_s=offset,
                    end_s=offset + scene_seconds,
                )
                expires = int(time.time()) + 1800
                signature = provider_input_signature(
                    self.media_secret, task_id, audio_name, expires
                )
                audio_url = (
                    f"{base_url}/api/v1/music-video/provider-input/{task_id}/"
                    f"{quote(audio_name)}?expires={expires}&signature={signature}"
                )

                import main as bot_runtime

                synced = asyncio.run(
                    bot_runtime._run_kling_lipsync_result_bytes(
                        video_url,
                        audio_url,
                        duration_ms=scene_seconds * 1000,
                        max_wait_s=900,
                    )
                )
                if not synced or len(synced) < 512 or synced[4:8] != b"ftyp":
                    raise RuntimeError(f"Kling не вернул lip-sync видео для сцены {index + 1}")
                synced_path = output_path.with_name(f"{output_path.stem}_{index + 1:02d}_lipsync.mp4")
                synced_path.write_bytes(synced)
                intermediate_video_paths.append(synced_path)
                scene_paths.append(str(synced_path))
                offset += scene_seconds

            result_path = assemble_singing_clip(
                scene_paths,
                str(master_excerpt),
                str(output_path),
                aspect_ratio="9:16",
            )
            return ProviderResult(
                {
                    "video_path": result_path,
                    "model": model,
                    "seconds": duration_s,
                    "size": "720x1280",
                    "audio_start_seconds": start_s,
                },
                {
                    "kind": "video",
                    "provider": self.provider_name,
                    "operation": "image-to-video+audio-driven-lip-sync",
                    "scenes": len(scene_lengths),
                },
            )
        finally:
            shutil.rmtree(input_dir, ignore_errors=True)
            for path in intermediate_video_paths:
                with contextlib.suppress(OSError):
                    path.unlink()
