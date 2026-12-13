from __future__ import annotations

import base64
import ipaddress
import logging
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID

import httpx

from neyrobot_prod.marketplace_assets import build_infographic, format_marketplace_image
from neyrobot_prod.marketplace_generation import (
    GenerationRequest,
    build_product_image_prompt,
    build_product_video_prompt,
)
from neyrobot_prod.marketplace_image_provider import ReferenceImage, _image_file
from neyrobot_prod.marketplace_profiles import marketplace_profile
from neyrobot_prod.marketplace_studio import Marketplace, Output, SHOT_ROLE_INSTRUCTIONS, SHOT_ROLE_NAMES
from app.providers.base import CostEstimate, ProviderCapabilities, ProviderRequest, ProviderResult


_IMAGE_OUTPUTS = {Output.PHOTOS, Output.INFOGRAPHICS, Output.COMPLETE}
_ROLE_COUNTS = {Output.PHOTOS: 2, Output.INFOGRAPHICS: 0, Output.VIDEO: 0, Output.COMPLETE: 3}
_MAIN_SHOTS = {
    Output.PHOTOS: ("main", "главное изображение товара, ракурс три четверти, весь товар в кадре"),
    Output.INFOGRAPHICS: ("main", "главное фото товара целиком, крупно, по центру; чистая обложка без текста и графики"),
    Output.COMPLETE: ("main", "главное фото товара целиком, крупно, ракурс три четверти; чистая обложка без текста и графики"),
}
log = logging.getLogger(__name__)


def _notify_provider_stage(request: ProviderRequest, provider_task_id: str, status: str) -> None:
    callback = request.on_provider_update
    if not provider_task_id or callback is None:
        return
    try:
        callback({"provider_task_id": provider_task_id, "status": status})
    except Exception as exc:
        log.warning(
            "Could not persist Marketplace video stage: exception=%s status=%s",
            type(exc).__name__,
            status,
        )


def _is_public_image_url(value: str) -> bool:
    parsed = urlsplit(value)
    if parsed.scheme != "https" or not parsed.hostname:
        return False
    try:
        address = ipaddress.ip_address(parsed.hostname)
    except ValueError:
        return parsed.hostname.casefold() not in {"localhost", "localhost.localdomain"}
    return address.is_global


def _image_bytes(value: str) -> bytes:
    if value.startswith("data:"):
        header, separator, encoded = value.partition(",")
        if not separator or ";base64" not in header.casefold():
            raise RuntimeError("Comet returned an unsupported image data URL")
        try:
            content = base64.b64decode(encoded, validate=True)
        except (ValueError, TypeError) as exc:
            raise RuntimeError("Comet returned invalid image data") from exc
        if not content or len(content) > 30_000_000:
            raise RuntimeError("Comet image is empty or too large")
        return content

    if not _is_public_image_url(value):
        raise RuntimeError("Comet returned an unsafe image URL")
    chunks: list[bytes] = []
    total = 0
    try:
        with httpx.stream("GET", value, timeout=90.0, follow_redirects=True, trust_env=False) as response:
            response.raise_for_status()
            if response.url.scheme != "https" or not response.headers.get("content-type", "").casefold().startswith("image/"):
                raise RuntimeError("Comet image URL did not return an HTTPS image")
            for chunk in response.iter_bytes():
                total += len(chunk)
                if total > 30_000_000:
                    raise RuntimeError("Comet image is too large")
                chunks.append(chunk)
    except httpx.HTTPError as exc:
        raise RuntimeError(f"Could not download the Comet image: {exc}") from exc
    content = b"".join(chunks)
    if not content:
        raise RuntimeError("Comet returned an empty image")
    return content


def _write_image(directory: Path, filename: str, content: bytes) -> Path:
    destination = directory / filename
    temporary = destination.with_suffix(destination.suffix + ".tmp")
    temporary.write_bytes(content)
    temporary.replace(destination)
    return destination


def _voiceover_config() -> dict[str, str]:
    provider = os.getenv("MARKETPLACE_TTS_PROVIDER", "auto").strip().lower() or "auto"
    if provider not in {"auto", "openai", "yandex", "openai-realtime"}:
        raise RuntimeError("MARKETPLACE_TTS_PROVIDER должен быть auto, openai, openai-realtime или yandex.")

    yandex_api_key = (
        os.getenv("YANDEX_SPEECHKIT_API_KEY", "").strip()
        or os.getenv("YANDEX_API_KEY", "").strip()
    )
    use_yandex = provider == "yandex" or (provider == "auto" and bool(yandex_api_key))
    if use_yandex:
        if not yandex_api_key:
            raise RuntimeError(
                "Для голоса Yandex SpeechKit задайте YANDEX_SPEECHKIT_API_KEY "
                "для сервисного аккаунта с ролью ai.speechkit-tts.user."
            )
        speed = float(os.getenv("MARKETPLACE_YANDEX_SPEED", "1.0"))
        if not 0.1 <= speed <= 3.0:
            raise RuntimeError("MARKETPLACE_YANDEX_SPEED должен быть в диапазоне от 0.1 до 3.0.")
        return {
            "provider": "yandex",
            "api_key": yandex_api_key,
            "voice": os.getenv("MARKETPLACE_YANDEX_VOICE", "marina").strip() or "marina",
            "emotion": os.getenv("MARKETPLACE_YANDEX_EMOTION", "friendly").strip() or "friendly",
            "speed": str(speed),
        }

    from app.services.realtime_speech import enabled, direct_key, MODEL
    if provider == "openai-realtime" or enabled():
        # Check credentials without issuing a provider request or exposing them.
        direct_key()
        return {"provider":"openai-realtime","model":MODEL,
                "voice":os.getenv("OPENAI_TTS_VOICE","nova").strip() or "coral"}

    api_key = os.getenv("OPENAI_TTS_KEY", "").strip() or os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key or api_key.startswith("sk-or-"):
        raise RuntimeError("Для AI-озвучки Marketplace не настроен OpenAI TTS.")
    return {
        "provider": "openai",
        "api_key": api_key,
        "base_url": (os.getenv("OPENAI_TTS_BASE_URL", "").strip() or "https://api.openai.com/v1").rstrip("/"),
        "model": os.getenv("OPENAI_TTS_MODEL", "gpt-4o-mini-tts").strip(),
        "voice": os.getenv("OPENAI_TTS_VOICE", "nova").strip() or "shimmer",
    }


def _create_voiceover(text: str, config: dict[str, str]) -> bytes:
    if config["provider"] == "openai-realtime":
        from app.services.realtime_speech import realtime_speech
        return realtime_speech(text, config["voice"], advertising=True)
    timeout = httpx.Timeout(connect=20.0, read=180.0, write=30.0, pool=20.0)
    try:
        if config["provider"] == "yandex":
            response = httpx.post(
                "https://tts.api.cloud.yandex.net/speech/v1/tts:synthesize",
                headers={"Authorization": f"Api-Key {config['api_key']}"},
                data={
                    "text": text,
                    "lang": "ru-RU",
                    "voice": config["voice"],
                    "emotion": config["emotion"],
                    "speed": config["speed"],
                    "format": "mp3",
                },
                timeout=timeout,
                follow_redirects=True,
                trust_env=False,
            )
        else:
            payload: dict[str, str] = {
                "model": config["model"],
                "voice": config["voice"],
                "input": text,
                "response_format": "mp3",
            }
            if config["model"] == "gpt-4o-mini-tts":
                payload["instructions"] = (
                    "Speak the supplied text exactly as written in natural standard Russian (ru-RU), "
                    "with a warm, clear advertising voice and a measured pace. Do not translate, rewrite, "
                    "omit words, or add product claims."
                )
            response = httpx.post(
                f"{config['base_url']}/audio/speech",
                headers={"Authorization": f"Bearer {config['api_key']}", "Content-Type": "application/json"},
                json=payload,
                timeout=timeout,
                follow_redirects=True,
                trust_env=False,
            )
        response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        raise RuntimeError(f"Сервис AI-озвучки вернул HTTP {exc.response.status_code}.") from exc
    except httpx.HTTPError as exc:
        raise RuntimeError("Не удалось создать AI-озвучку ролика.") from exc
    audio = bytes(response.content or b"")
    if not audio or len(audio) > 8 * 1024 * 1024:
        raise RuntimeError("Сервис AI-озвучки вернул пустой или слишком большой файл.")
    return audio

def _ffmpeg_binary() -> str:
    ffmpeg = os.getenv("FFMPEG_BIN", "").strip() or shutil.which("ffmpeg")
    if not ffmpeg:
        try:
            import imageio_ffmpeg
            ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
        except (ImportError, RuntimeError) as exc:
            raise RuntimeError("FFmpeg недоступен для сборки ролика с AI-озвучкой.") from exc
    return ffmpeg


def _voice_fit_filter(audio_seconds: float, video_seconds: int) -> str:
    """Preserve the complete approved script instead of cutting its final words."""
    import math
    if not math.isfinite(audio_seconds) or not 0 < audio_seconds <= 1.25 * (video_seconds - 0.15):
        raise ValueError("Озвучка слишком длинная для ролика. Сократите текст.")
    tempo = max(1.0, audio_seconds / (video_seconds - 0.15))
    return f"atempo={tempo:.6f},apad,atrim=duration={video_seconds}"


def _mux_voiceover(video_path: Path, audio_bytes: bytes, duration_seconds: int) -> None:
    ffmpeg = _ffmpeg_binary()
    with tempfile.TemporaryDirectory(prefix="neyronix-marketplace-voice-") as temp_dir:
        root = Path(temp_dir)
        audio_path = root / "voiceover.mp3"
        output_path = root / "product-review.mp4"
        audio_path.write_bytes(audio_bytes)
        from app.providers.video_translation import audio_duration
        voice_filter = _voice_fit_filter(audio_duration(audio_path), duration_seconds)
        result = subprocess.run(
            [
                ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                "-i", str(video_path), "-i", str(audio_path),
                "-filter:a", voice_filter,
                "-map", "0:v:0", "-map", "1:a:0", "-t", str(duration_seconds),
                "-c:v", "copy", "-c:a", "aac", "-b:a", "160k",
                "-movflags", "+faststart", str(output_path),
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            timeout=int(os.getenv("FFMPEG_MUX_TIMEOUT_S", "240")),
            check=False,
        )
        if result.returncode != 0 or not output_path.is_file() or output_path.stat().st_size < 1024:
            raise RuntimeError("Не удалось собрать видеообзор с AI-озвучкой.")
        replacement = video_path.with_suffix(".vo.mp4")
        replacement.write_bytes(output_path.read_bytes())
        replacement.replace(video_path)


class MarketplaceProvider:
    """Generate the selected marketplace photo package or a vertical product video."""

    def __init__(
        self,
        client,
        *,
        model_allowlist: tuple[str, ...],
        edit_model_allowlist: tuple[str, ...],
        credits: int,
        data_dir: str,
        video_client=None,
        video_model_allowlist: tuple[str, ...] = (),
        video_credits: int = 45,
        video_enabled: bool = False,
    ):
        allowed = set(model_allowlist)
        self.model = next(
            (item.strip() for item in edit_model_allowlist if item.strip() in allowed),
            "",
        )
        self.client = client
        self.credits = max(1, int(credits))
        self.data_dir = data_dir
        self.video_client = video_client
        self.video_model = next(
            (str(item).strip().removeprefix("comet:") for item in video_model_allowlist if str(item).strip()),
            "",
        )
        self.video_credits = max(1, int(video_credits))
        self.video_enabled = bool(video_enabled)

    @property
    def image_available(self) -> bool:
        return bool(self.model and getattr(self.client, "available", False))

    @property
    def video_available(self) -> bool:
        return bool(
            self.video_enabled
            and self.video_model
            and self.video_client
            and getattr(self.video_client, "available", False)
        )

    @property
    def available(self) -> bool:
        return self.image_available or self.video_available

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            frozenset({"marketplace", "image_edit", "product_video", "voiceover"}),
            "comet-marketplace",
        )

    @staticmethod
    def _shot_plan(output: Output, raw_roles: object) -> tuple[tuple[str, str], ...]:
        if output not in _IMAGE_OUTPUTS:
            raise ValueError("Для видео используется отдельный видеоконвейер.")
        roles = raw_roles if isinstance(raw_roles, list) else []
        required = _ROLE_COUNTS[output]
        if (
            len(roles) != required
            or len(set(roles)) != len(roles)
            or any(not isinstance(role, str) or role not in SHOT_ROLE_INSTRUCTIONS for role in roles)
        ):
            raise ValueError("План дополнительных кадров не соответствует выбранному комплекту.")
        main = _MAIN_SHOTS[output]
        return (main, *((role, SHOT_ROLE_INSTRUCTIONS[role]) for role in roles))

    def estimate_cost(self, request: ProviderRequest) -> CostEstimate:
        payload = request.payload
        try:
            output = Output(str(payload.get("output") or ""))
        except ValueError as exc:
            raise ValueError("Выберите формат результата Marketplace.") from exc
        if output == Output.VIDEO:
            if not self.video_available:
                raise RuntimeError("Видеогенерация Marketplace через Comet сейчас не настроена.")
            script = str(payload.get("video_script") or "").strip()
            if not script or len(script.split()) > 40 or len(script) > 1200:
                raise ValueError("Для видеоролика нужен проверенный текст озвучки до 40 слов.")
            if payload.get("video_duration_seconds") != 15 or payload.get("aspect_ratio") != "9:16":
                raise ValueError("Видеоролик Marketplace создаётся в формате 9:16 длительностью 15 секунд.")
            _voiceover_config()
            _ffmpeg_binary()
            return CostEstimate(credits=self.video_credits, provider_name="comet-marketplace-video")
        if not self.image_available:
            raise RuntimeError("Comet marketplace image editing is not configured")
        if not self.model:
            raise RuntimeError("No Comet image-edit model is enabled for Marketplace")
        shots = self._shot_plan(output, payload.get("shot_roles", []))
        return CostEstimate(credits=self.credits * len(shots), provider_name="comet-marketplace")

    def create(self, request: ProviderRequest) -> ProviderResult:
        payload = request.payload
        try:
            marketplace = Marketplace(str(payload.get("marketplace") or ""))
            output = Output(str(payload.get("output") or ""))
        except ValueError as exc:
            raise ValueError("Выберите поддерживаемую площадку и формат Marketplace.") from exc
        brief = str(payload.get("brief") or "").strip()
        asset_ids = payload.get("asset_ids")
        reference_paths = payload.get("reference_paths")
        mime_types = payload.get("reference_mime_types")
        progress = payload.get("provider_progress")
        progress = progress if isinstance(progress, dict) else {}
        provider_task_id = str(progress.get("provider_task_id") or "").strip()
        if str(progress.get("status") or "").casefold() in {"failed", "error"}:
            provider_task_id = ""
        if not brief or len(brief) > 4000:
            raise ValueError("Добавьте описание товара и подтверждённые характеристики.")
        if not isinstance(asset_ids, list) or not 1 <= len(asset_ids) <= 30:
            raise ValueError("Загрузите от 1 до 30 фотографий товара.")
        if not provider_task_id:
            if not isinstance(reference_paths, list) or len(reference_paths) != len(asset_ids):
                raise ValueError("Не удалось подготовить фотографии товара.")
            if not isinstance(mime_types, list) or len(mime_types) != len(asset_ids):
                raise ValueError("Не удалось проверить форматы фотографий товара.")

        references: list[ReferenceImage] = []
        if not provider_task_id:
            for index, (raw_path, raw_mime) in enumerate(zip(reference_paths, mime_types), start=1):
                path = Path(str(raw_path)).resolve()
                mime_type = str(raw_mime or "")
                if mime_type not in {"image/jpeg", "image/png", "image/webp"} or not path.is_file():
                    raise ValueError("Поддерживаются только загруженные JPEG, PNG и WebP фотографии.")
                content = path.read_bytes()
                if not content or len(content) > 20_000_000:
                    raise ValueError("Фотография пуста или превышает 20 МБ.")
                references.append(
                    ReferenceImage(filename=f"reference-{index}{path.suffix or '.jpg'}", content=content, mime_type=mime_type)
                )

        try:
            task_id = str(UUID(str(payload.get("task_id") or "")))
        except (TypeError, ValueError) as exc:
            raise ValueError("Некорректный ID задания Marketplace.") from exc
        try:
            user_id = int(payload.get("user_id"))
        except (TypeError, ValueError) as exc:
            raise ValueError("Не удалось определить владельца задания.") from exc
        task_directory = Path(self.data_dir).resolve() / "generated" / str(user_id) / f"marketplace-{task_id}"
        task_directory.mkdir(parents=True, exist_ok=True)

        generation = GenerationRequest(
            output=output,
            marketplace=marketplace.value,
            reference_file_ids=tuple(str(item) for item in asset_ids),
            brief=brief,
            video_script=str(payload.get("video_script") or "").strip(),
            video_duration_seconds=int(payload.get("video_duration_seconds") or 15),
            aspect_ratio=str(payload.get("aspect_ratio") or "9:16"),
            shot_roles=tuple(str(item) for item in payload.get("shot_roles", []) if isinstance(item, str)),
        )

        if output == Output.VIDEO:
            if not self.video_available:
                raise RuntimeError("Видеогенерация Marketplace через Comet сейчас не настроена.")
            script = generation.video_script
            voice_config = _voiceover_config()
            video_path = task_directory / "01-product-review.mp4"
            video_result = self.video_client.generate(
                model=self.video_model,
                prompt=build_product_video_prompt(generation),
                input_reference_path=(
                    str(Path(reference_paths[0]).resolve())
                    if reference_paths and not provider_task_id
                    else None
                ),
                mime_type=references[0].mime_type if references else "image/jpeg",
                seconds=15,
                size="720x1280",
                output_path=str(video_path),
                provider_task_id=provider_task_id or None,
                on_update=request.on_provider_update,
            )
            if not video_path.is_file() or video_path.stat().st_size < 1024:
                raise RuntimeError("Comet не сохранил готовое видео Marketplace.")
            provider_task_id = str(
                video_result.get("provider_task_id") if isinstance(video_result, dict) else ""
            ).strip() or provider_task_id
            _notify_provider_stage(request, provider_task_id, "voiceover")
            audio = _create_voiceover(script, voice_config)
            _notify_provider_stage(request, provider_task_id, "assembling")
            _mux_voiceover(video_path, audio, 15)
            return ProviderResult(
                {
                    "media_type": "video",
                    "marketplace": marketplace.value,
                    "model": self.video_model,
                    "video_path": str(video_path),
                    "seconds": 15,
                    "size": "720x1280",
                },
                {"kind": "marketplace", "provider": "comet-marketplace-video", "model": self.video_model},
            )

        if not self.image_available:
            raise RuntimeError("Comet marketplace image editing is not configured")
        shots = self._shot_plan(output, payload.get("shot_roles", []))
        image_file = _image_file(tuple(references))
        image_name = Path(getattr(image_file, "name", "product-reference.jpg")).name
        input_mime = references[0].mime_type if len(references) == 1 else "image/jpeg"
        generated: list[tuple[str, Path]] = []
        infographic_source: bytes | None = None
        try:
            for index, (name, instruction) in enumerate(shots, start=1):
                with tempfile.TemporaryDirectory(prefix="neyronix-marketplace-") as temp_dir:
                    reference_path = Path(temp_dir) / image_name
                    image_file.seek(0)
                    reference_path.write_bytes(image_file.read())
                    response = self.client.edit(
                        model=self.model,
                        prompt=build_product_image_prompt(generation, shot_instruction=instruction),
                        image_path=str(reference_path),
                        mime_type=input_mime,
                        size=marketplace_profile(marketplace.value).provider_size,
                        quality="medium",
                        output_format="png",
                    )
                image_url = response.get("image_url") if isinstance(response, dict) else None
                if not isinstance(image_url, str) or not image_url:
                    raise RuntimeError("Comet did not return a product image")
                raw_image_content = _image_bytes(image_url)
                image_content = format_marketplace_image(raw_image_content, marketplace.value)
                if index == 1:
                    # Use the same full-bleed, platform-sized canvas as the
                    # cover. Overlay facts directly, without a new panel.
                    infographic_source = image_content
                image_path = _write_image(task_directory, f"{index:02d}-{name}.png", image_content)
                generated.append((name, image_path))
        finally:
            image_file.close()

        if output in {Output.INFOGRAPHICS, Output.COMPLETE}:
            if infographic_source is None:
                raise RuntimeError("Не удалось сохранить полноформатную основу инфографики.")
            infographic = build_infographic(
                infographic_source,
                brief,
                marketplace=marketplace.value,
            )
            generated.append(
                ("infographic", _write_image(task_directory, f"{len(generated) + 1:02d}-infographic.png", infographic))
            )

        result = {
            "media_type": "images",
            "marketplace": marketplace.value,
            "model": self.model,
            "images": [
                {"path": str(path), "name": path.name, "label": "Инфографика" if name == "infographic" else "Главное фото" if name == "main" else SHOT_ROLE_NAMES.get(name, name)}
                for name, path in generated
            ],
        }
        return ProviderResult(
            result,
            {"kind": "marketplace", "provider": "comet-marketplace", "model": self.model},
        )
