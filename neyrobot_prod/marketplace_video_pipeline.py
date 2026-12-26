"""Durable Seedance video generation and delivery for product advertisements."""
from __future__ import annotations

from contextlib import suppress
import asyncio
import hashlib
import json
import logging
import math
import os
import re
import shutil
import subprocess
import tempfile
import time
from dataclasses import replace
from pathlib import Path

from video_studio import seedance_generate

from .marketplace_generation import (
    build_product_video_prompt,
    ensure_paid_generation_ready,
    prepare_generation,
)
from .marketplace_pricing import MarketplaceQuote
from .marketplace_studio import Output
from .marketplace_telegram_media import download_reference_images
from .marketplace_usd_ledger import Reservation

log = logging.getLogger(__name__)

HEYGEN_TTS_BASE_URL = "https://api.heygen.com"
HEYGEN_REX_VOICE_ID = "baae7852b7824c8aaec62fc1c4e3064b"
HEYGEN_TTS_MODELS = {
    "heygen-voice-1-turbo-free",
    "heygen-voice-1-turbo",
    "heygen-voice-1",
}


def _billing_notice(metadata: dict) -> str:
    if bool((metadata or {}).get("billing_exempt")):
        return (
            "С баланса NEYRONIX списание: 0 кр. Если запрос дошёл до Comet, "
            "Comet может списать стоимость со своего API-баланса отдельно."
        )
    return "Сумма остаётся зарезервированной до сверки."


class VideoGenerationUncertainError(RuntimeError):
    """The provider or Telegram may have accepted work; never start a duplicate."""


class VideoGenerationFailedError(RuntimeError):
    """The provider definitively failed before delivering an output."""


class HeyGenVoiceoverError(RuntimeError):
    """A safe, user-facing HeyGen TTS error without response bodies or secrets."""


def _job_directory(artifact_dir: str, job_id: str) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", str(job_id or "")):
        raise ValueError("Некорректный идентификатор видеозадания.")
    return Path(artifact_dir) / job_id


def _write_json_atomic(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8") as output:
        json.dump(payload, output, ensure_ascii=False, sort_keys=True)
        output.flush()
        os.fsync(output.fileno())
    temporary.replace(path)


def _write_video_atomic(directory: Path, content: bytes) -> Path:
    if not content:
        raise ValueError("Seedance вернул пустой MP4-файл.")
    directory.mkdir(parents=True, exist_ok=True)
    destination = directory / "01-product-ad.mp4"
    temporary = directory / "01-product-ad.mp4.tmp"
    with temporary.open("wb") as output:
        output.write(content)
        output.flush()
        os.fsync(output.fileno())
    temporary.replace(destination)
    return destination


def _russian_voiceover_config() -> dict:
    api_key = os.getenv("HEYGEN_API_KEY", "").strip()
    if not api_key:
        raise ValueError(
            "Русская озвучка через HeyGen не настроена: HEYGEN_API_KEY не задан. "
            "Seedance не запускался."
        )
    model = (
        os.getenv("HEYGEN_MARKETPLACE_TTS_MODEL", "").strip()
        or "heygen-voice-1-turbo-free"
    )
    if model not in HEYGEN_TTS_MODELS:
        raise ValueError("Указана неизвестная модель HeyGen для озвучки.")
    return {
        "api_key": api_key,
        "base_url": HEYGEN_TTS_BASE_URL,
        "model": model,
        "voice_id": (
            os.getenv("HEYGEN_MARKETPLACE_VOICE_ID", "").strip()
            or HEYGEN_REX_VOICE_ID
        ),
        "language": "ru",
    }


def _voiceover_audio_path(directory: Path, text: str) -> Path:
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
    return directory / f"02-russian-voiceover-{digest}.mp3"


def _write_bytes_atomic(path: Path, content: bytes) -> None:
    if not content:
        raise ValueError("Не удалось сохранить пустой файл.")
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("wb") as output:
        output.write(content)
        output.flush()
        os.fsync(output.fileno())
    temporary.replace(path)


async def _create_russian_voiceover(text: str, config: dict) -> bytes:
    import httpx

    text = str(text or "").strip()
    if not text or len(text) > 10_000:
        raise ValueError("Текст русской озвучки пустой или слишком длинный для HeyGen.")
    model = str(config["model"])
    payload = {
        "model": model,
        "voice_id": str(config["voice_id"]),
        "text": text,
        "language": str(config.get("language") or "ru"),
        "expressiveness_boost": 0.8,
        "output_format": {
            "encoding": "mp3",
            "sample_rate_hertz": 44_100,
            "bitrate_bps": 128_000,
        },
    }
    timeout = httpx.Timeout(connect=20.0, read=180.0, write=30.0, pool=20.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            response = await client.post(
                f"{str(config['base_url']).rstrip('/')}/v3/models/audio/tts/stream",
                headers={
                    "X-Api-Key": str(config["api_key"]),
                    "Content-Type": "application/json",
                    "Accept": "audio/mpeg",
                },
                json=payload,
            )
        except httpx.RequestError as exc:
            raise HeyGenVoiceoverError(
                "Не удалось получить ответ от HeyGen. Озвучка не подтверждена; "
                "проверьте задания и баланс HeyGen перед повтором."
            ) from exc
    if response.status_code >= 400:
        code = ""
        param = ""
        try:
            body = response.json()
            error = body.get("error", body) if isinstance(body, dict) else {}
            if isinstance(error, dict):
                code = str(error.get("code") or "").strip()
                param = str(error.get("param") or "").strip()
        except ValueError:
            pass
        if response.status_code == 402 and code == "insufficient_credit" and model.endswith("-free"):
            raise HeyGenVoiceoverError(
                "У HeyGen закончились бесплатные генерации Rex. Платная озвучка не включена; "
                "Seedance не запускался."
            )
        if response.status_code in {401, 403}:
            raise HeyGenVoiceoverError(
                "HeyGen не принял ключ или у ключа нет разрешения voices:write. "
                "Seedance не запускался."
            )
        if response.status_code == 400 and param == "voice_id":
            raise HeyGenVoiceoverError(
                "HeyGen не нашёл активный голос Rex по его ID. Проверьте ID голоса Rex в HeyGen. "
                "Seedance не запускался."
            )
        if response.status_code == 402:
            raise HeyGenVoiceoverError(
                "В HeyGen нет доступных API-кредитов для озвучки. Seedance не запускался."
            )
        suffix = f" ({code})" if code else ""
        raise HeyGenVoiceoverError(
            f"HeyGen не создал озвучку: HTTP {response.status_code}{suffix}. "
            "Seedance не запускался."
        )
    audio = bytes(response.content or b"")
    if not audio or len(audio) > 8 * 1024 * 1024:
        raise HeyGenVoiceoverError("HeyGen вернул пустой или слишком большой файл озвучки.")
    return audio


def _probe_duration(path: Path) -> float:
    configured = os.getenv("FFPROBE_BIN", "").strip()
    executable = configured or shutil.which("ffprobe")
    if not executable:
        raise RuntimeError("FFprobe недоступен для подготовки видеоролика.")
    result = subprocess.run(
        [
            executable, "-v", "error", "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1", str(path),
        ],
        capture_output=True, text=True, timeout=30, check=False,
    )
    if result.returncode != 0:
        raise RuntimeError("Не удалось определить длительность аудио или видео.")
    try:
        duration = float(result.stdout.strip())
    except (TypeError, ValueError) as exc:
        raise RuntimeError("FFprobe вернул некорректную длительность.") from exc
    if not math.isfinite(duration) or duration <= 0:
        raise RuntimeError("FFprobe вернул некорректную длительность.")
    return duration


async def _ensure_russian_voiceover(
    text: str, directory: Path, config: dict | None, target_seconds: int
) -> Path:
    path = _voiceover_audio_path(directory, text)
    if not path.is_file() or path.stat().st_size == 0:
        if config is None:
            config = _russian_voiceover_config()
        audio = await _create_russian_voiceover(text, config)
        await asyncio.to_thread(_write_bytes_atomic, path, audio)
    duration = await asyncio.to_thread(_probe_duration, path)
    if duration > max(4, int(target_seconds)) * 1.35:
        raise ValueError(
            "Подтверждённый текст не помещается в длительность ролика. "
            "Сократите текст перед повторным запуском."
        )
    return path


def _mux_russian_voiceover_sync(video_bytes: bytes, audio_bytes: bytes) -> bytes:
    if not video_bytes or not audio_bytes:
        raise ValueError("Нет видео или русской аудиодорожки для сборки.")
    ffmpeg = os.getenv("FFMPEG_BIN", "").strip() or shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("FFmpeg недоступен для сборки MP4.")
    with tempfile.TemporaryDirectory(prefix="neyro_marketplace_voiceover_") as temp_dir:
        root = Path(temp_dir)
        video_path = root / "source.mp4"
        audio_path = root / "voiceover.mp3"
        output_path = root / "product-ad.mp4"
        video_path.write_bytes(video_bytes)
        audio_path.write_bytes(audio_bytes)
        video_duration = _probe_duration(video_path)
        audio_duration = _probe_duration(audio_path)
        if audio_duration > video_duration * 1.35:
            raise ValueError(
                "Текст озвучки длиннее видеоролика. Сократите текст перед повторным запуском."
            )
        tempo = max(1.0, audio_duration / video_duration)
        result = subprocess.run(
            [
                ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                "-i", str(video_path), "-i", str(audio_path),
                "-filter:a", (
                    f"atempo={tempo:.5f},apad,atrim=duration={video_duration:.3f}"
                ),
                "-map", "0:v:0", "-map", "1:a:0", "-t", f"{video_duration:.3f}",
                "-c:v", "copy", "-c:a", "aac", "-b:a", "160k",
                "-movflags", "+faststart", str(output_path),
            ],
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
            timeout=int(os.getenv("FFMPEG_MUX_TIMEOUT_S", "240")), check=False,
        )
        if result.returncode != 0 or not output_path.is_file() or output_path.stat().st_size < 1024:
            raise RuntimeError("Не удалось собрать рекламный MP4 с русской озвучкой.")
        return output_path.read_bytes()


def _video_caption(duration_seconds: int, *, recovered: bool = False) -> str:
    prefix = "Восстановленная AI-реклама товара" if recovered else "AI-реклама товара"
    return f"{prefix} · Seedance · HeyGen Rex · {duration_seconds} сек · 9:16"


def _provider_config(provider_config: dict) -> dict:
    if not isinstance(provider_config, dict):
        raise ValueError("Seedance через Comet не настроен.")
    config = {
        "api_key": str(provider_config.get("api_key") or "").strip(),
        "base_url": str(provider_config.get("base_url") or "").strip(),
        "model": str(provider_config.get("model") or "").strip(),
        "model_fallbacks": tuple(provider_config.get("model_fallbacks") or ()),
        "create_path": str(provider_config.get("create_path") or "/v1/videos").strip(),
    }
    if not config["api_key"] or not config["base_url"] or not config["model"]:
        raise ValueError("Seedance через Comet не настроен. Средства не списаны.")
    return config


def validate_video_quote(request, quote: MarketplaceQuote, provider_config: dict) -> dict:
    """Check quoted video dimensions before telling the user or reserving funds.

    Seedance aliases share the same per-second pricing rule, so a change between
    the quoted alias and the active alias must not invalidate an otherwise
    identical quote.
    """
    config = _provider_config(provider_config)
    checks = {
        "output": request.output == Output.VIDEO,
        "reference": bool(request.reference_file_ids),
        "provider_image_count": quote.provider_image_count == 1,
        "delivered_image_count": quote.delivered_image_count == 1,
        "selected_reference_count": quote.selected_reference_count == 1,
        "duration_seconds": quote.duration_seconds == request.video_duration_seconds,
    }
    failed = [name for name, passed in checks.items() if not passed]
    if quote.model.strip() != config["model"]:
        log.info("Marketplace video quote uses a different Seedance model alias than runtime")
    if failed:
        log.error("Marketplace video quote preflight rejected fields=%s", ",".join(failed))
        raise ValueError(
            "Параметры ролика изменились после расчёта. Средства не списаны. "
            "Нажмите «Рассчитать стоимость» ещё раз, затем подтвердите запуск."
        )
    return config


def _reservation(job) -> Reservation:
    return Reservation(
        key=job.key,
        user_id=job.user_id,
        cents=job.cents,
        tx_id=job.tx_id,
        status=job.status,
        newly_reserved=False,
    )


def _update_recovered_draft(ledger, user_id: int, job_id: str, *, delivered: bool) -> None:
    """Clear only the wizard draft that owns this recovered job."""
    db_path = getattr(ledger, "db_path", None)
    if not db_path or not user_id or not job_id:
        return
    import sqlite3

    try:
        with sqlite3.connect(db_path, timeout=20) as con:
            row = con.execute(
                "SELECT payload FROM marketplace_drafts WHERE user_id=?",
                (int(user_id),),
            ).fetchone()
            if not row:
                return
            payload = json.loads(row[0])
            if not isinstance(payload, dict) or payload.get("generation_job_id") != job_id:
                return
            if delivered:
                con.execute(
                    "DELETE FROM marketplace_drafts WHERE user_id=?",
                    (int(user_id),),
                )
            else:
                payload["generation_job_id"] = ""
                con.execute(
                    "UPDATE marketplace_drafts SET payload=?,updated_ts=? WHERE user_id=?",
                    (json.dumps(payload, ensure_ascii=False), int(time.time()), int(user_id)),
                )
    except (sqlite3.Error, TypeError, ValueError) as exc:
        log.warning(
            "Marketplace recovered draft cleanup failed user_id=%s job=%s error=%s",
            user_id, job_id, type(exc).__name__,
        )


def _is_definitive_provider_failure(error: Exception) -> bool:
    message = str(error).lower()
    return any(marker in message for marker in (
        "не удалось запустить seedance через comet:",
        "seedance завершился с ошибкой:",
        "seedance отклонил готовящееся видео",
        "провайдер seedance отклонил входной кадр",
    ))


async def _release_before_provider_call(ledger, reservation, error: str) -> bool:
    """Clear a hold when Comet has definitely not received a create request."""
    with suppress(Exception):
        if await ledger.mark_provider_failed(reservation, error=error):
            return True
    with suppress(Exception):
        return bool(await ledger.release(reservation))
    return False


async def _send_video(*, bot, chat_id: int, path: Path, quote: MarketplaceQuote,
                      recovered: bool = False):
    with path.open("rb") as video:
        return await bot.send_video(
            chat_id=chat_id,
            video=video,
            caption=_video_caption(quote.duration_seconds, recovered=recovered),
            supports_streaming=True,
        )


async def generate_video_and_deliver(
    *,
    project,
    bot,
    chat_id: int,
    provider_config: dict,
    credit_ledger,
    user_id: int,
    quote: MarketplaceQuote,
    quote_accepted: bool,
    provider_enabled: bool = False,
    billing_exempt: bool = False,
    job_id: str,
    artifact_dir: str = "/data/marketplace_jobs",
):
    """Generate one quoted video and charge only non-exempt accounts."""
    request = prepare_generation(project)
    ensure_paid_generation_ready(
        provider_enabled=provider_enabled,
        quoted_credits=quote.amount_cents if isinstance(quote, MarketplaceQuote) else None,
        quote_accepted=quote_accepted,
    )
    if not isinstance(quote, MarketplaceQuote) or quote.media_type != "video":
        raise ValueError("Нет подтверждённого расчёта стоимости видеоролика.")
    config = validate_video_quote(request, quote, provider_config)
    voiceover_config = _russian_voiceover_config()
    if not isinstance(job_id, str) or not job_id.strip():
        raise ValueError("Для платной видеогенерации необходим уникальный ID задания.")

    # Seedance accepts one product image. Do not fetch a large uploaded album.
    first_reference = replace(request, reference_file_ids=request.reference_file_ids[:1])
    references = await download_reference_images(bot, first_reference)
    prompt = build_product_video_prompt(request)
    directory = _job_directory(artifact_dir, job_id)
    manifest_path = directory / "seedance-task.json"
    manifest = {
        "schema_version": 1,
        "job_id": job_id,
        "media_type": "video",
        "chat_id": int(chat_id),
        "duration_seconds": quote.duration_seconds,
        "aspect_ratio": request.aspect_ratio,
        "model": config["model"],
        "create_path": config["create_path"],
        "task_id": None,
        "voiceover_text": request.video_script.strip(),
        "voiceover_provider": "heygen",
        "voiceover_model": voiceover_config["model"],
        "voiceover_voice_id": voiceover_config["voice_id"],
        "voiceover_language": voiceover_config["language"],
        "status": "submitting",
    }
    key = f"marketplace:{int(user_id)}:{job_id}"
    reservation = await credit_ledger.reserve(
        user_id=int(user_id),
        amount=quote.amount_cents,
        idempotency_key=key,
        provider_cost_usd=quote.provider_cost_usd,
        credits=quote.credits,
        expected_outputs=1,
        billing_exempt=billing_exempt,
        metadata={
            "chat_id": int(chat_id),
            "job_id": job_id,
            "model": quote.model,
            "quality": quote.quality,
            "output": Output.VIDEO.value,
            "media_type": "video",
            "duration_seconds": quote.duration_seconds,
            "aspect_ratio": request.aspect_ratio,
            "marketplace": request.marketplace,
            "billing_exempt": billing_exempt,
        },
    )
    if reservation is None:
        raise RuntimeError("Недостаточно средств на доступном балансе.")
    if not reservation.newly_reserved:
        if reservation.status in {"failed", "released"}:
            raise VideoGenerationFailedError(
                "Предыдущее задание завершилось без списания. Можно получить расчёт и попробовать снова."
            )
        try:
            previous_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            previous_manifest = {}
        has_task_id = bool(str(previous_manifest.get("task_id") or "").strip())
        if reservation.status == "delivered":
            raise VideoGenerationUncertainError(
                "Этот ролик уже создан и отправлен. Повторный запрос в Comet не отправлен."
            )
        if previous_manifest.get("status") == "ready":
            recovery_status = (
                "Готовый MP4 уже сохранён; бот восстановит доставку этого файла без новой генерации."
            )
        elif has_task_id:
            recovery_status = "ID Comet сохранён; бот сможет продолжить эту же задачу при восстановлении."
        elif reservation.status == "provider_started":
            recovery_status = (
                "Первый запуск ещё сверяется; ID пока не записан. Дождитесь результата, "
                "повторный запрос не отправлялся."
            )
        else:
            recovery_status = (
                "ID Comet не сохранился; автоматическая проверка этой задачи невозможна. "
                "Проверьте историю задач в Comet перед новым запуском."
            )
        if billing_exempt:
            raise VideoGenerationUncertainError(
                "Это видеозадание уже запускалось. Новый запрос в Comet не отправлен, "
                "чтобы не создать дубль. "
                + _billing_notice({"billing_exempt": True})
                + " " + recovery_status
            )
        raise VideoGenerationUncertainError(
            "Это видеозадание уже запускалось. Повторный запуск заблокирован; "
            + _billing_notice({"billing_exempt": False}) + " " + recovery_status
        )

    # Do not create or overwrite a recovery manifest until the idempotency
    # check confirms this is a new job. A duplicate button press must preserve
    # any Comet task ID already written by the original request.
    _write_json_atomic(manifest_path, manifest)

    operation_id = f"comet-seedance:{job_id}"
    try:
        # Persist a recovery record before the external POST. This closes the
        # crash window between reserving funds and recording the Comet task.
        recorded = await credit_ledger.record_output(
            reservation, index=0, path=str(manifest_path)
        )
    except Exception as exc:
        released = await _release_before_provider_call(
            credit_ledger, reservation,
            "failed to record recovery manifest before Comet POST",
        )
        if released:
            raise VideoGenerationFailedError(
                "Ролик не запускался в Comet. Резерв отменён; можно попробовать ещё раз."
            ) from exc
        raise VideoGenerationUncertainError(
            "Не удалось подтвердить отмену резерва до запуска. Comet ещё не вызывался; "
            "повторный платный запуск заблокирован до сверки состояния резерва."
        ) from exc
    if not recorded:
        released = await _release_before_provider_call(
            credit_ledger, reservation,
            "recovery manifest could not be recorded before Comet POST",
        )
        if released:
            raise VideoGenerationFailedError(
                "Ролик не запускался в Comet. Резерв отменён; можно попробовать ещё раз."
            )
        raise VideoGenerationUncertainError(
            "Не удалось подтвердить отмену резерва до запуска. Comet ещё не вызывался; "
            "повторный платный запуск заблокирован до сверки состояния резерва."
        )

    try:
        voiceover_path = await _ensure_russian_voiceover(
            request.video_script.strip(), directory, voiceover_config,
            request.video_duration_seconds,
        )
        manifest["voiceover_file"] = voiceover_path.name
        manifest["status"] = "voiceover_ready"
        _write_json_atomic(manifest_path, manifest)
    except Exception as exc:
        manifest["status"] = "voiceover_failed"
        with suppress(Exception):
            _write_json_atomic(manifest_path, manifest)
        released = await _release_before_provider_call(
            credit_ledger, reservation,
            "Russian marketplace voice-over failed before Seedance create",
        )
        detail = (
            " Причина: " + str(exc)
            if isinstance(exc, (HeyGenVoiceoverError, ValueError))
            else ""
        )
        if released:
            raise VideoGenerationFailedError(
                "Не удалось подготовить русскую озвучку; Seedance не запускался, "
                "резерв отменён." + detail
            ) from exc
        raise VideoGenerationUncertainError(
            "Не удалось подтвердить отмену резерва до запуска Seedance."
        ) from exc

    try:
        started = await credit_ledger.mark_provider_started(
            reservation, operation_id=operation_id
        )
    except Exception as exc:
        released = await _release_before_provider_call(
            credit_ledger, reservation,
            "failed to persist Comet start before provider call",
        )
        if released:
            raise VideoGenerationFailedError(
                "Ролик не запускался в Comet. Резерв отменён; можно попробовать ещё раз."
            ) from exc
        raise VideoGenerationUncertainError(
            "Не удалось подтвердить состояние резерва до запуска. Comet не вызывался; "
            "повторный платный запуск заблокирован до сверки."
        ) from exc
    if not started:
        released = await _release_before_provider_call(
            credit_ledger, reservation,
            "Comet start could not be persisted before provider call",
        )
        if released:
            raise VideoGenerationFailedError(
                "Ролик не запускался в Comet. Резерв отменён; можно попробовать ещё раз."
            )
        raise VideoGenerationUncertainError(
            "Не удалось подтвердить состояние резерва до запуска. Comet не вызывался; "
            "повторный платный запуск заблокирован до сверки."
        )

    def remember_task_id(task_id: str) -> None:
        value = str(task_id or "").strip()
        if not value:
            return
        manifest["task_id"] = value
        manifest["status"] = "processing"
        try:
            _write_json_atomic(manifest_path, manifest)
        except Exception:
            log.exception("Marketplace video task ID could not be persisted job=%s", job_id)

    try:
        content = await seedance_generate(
            **config,
            prompt=prompt,
            seconds=request.video_duration_seconds,
            aspect=request.aspect_ratio,
            reference_bytes=references[0].content,
            reference_name=references[0].filename,
            on_task_id=remember_task_id,
        )
        _write_bytes_atomic(directory / "02-seedance-source.mp4", content)
        manifest["status"] = "seedance_ready"
        _write_json_atomic(manifest_path, manifest)
        content = await asyncio.to_thread(
            _mux_russian_voiceover_sync, content, voiceover_path.read_bytes()
        )
        path = _write_video_atomic(directory, content)
        manifest["status"] = "ready"
        _write_json_atomic(manifest_path, manifest)
        if not await credit_ledger.record_output(
            reservation, index=0, path=str(path)
        ):
            raise RuntimeError("Не удалось сохранить готовый MP4 в биллинге.")
    except Exception as exc:
        if _is_definitive_provider_failure(exc):
            manifest["status"] = "failed"
            with suppress(Exception):
                _write_json_atomic(manifest_path, manifest)
            released = await credit_ledger.mark_provider_failed(reservation, error=str(exc))
            if released:
                raise VideoGenerationFailedError(
                    "Seedance не создал ролик. Списание отменено; можно исправить задание и попробовать снова."
                ) from exc
            await credit_ledger.mark_delivery_unknown(reservation, error=str(exc))
            raise VideoGenerationUncertainError(
                "Seedance сообщил об ошибке, но статус резерва не подтвердился."
            ) from exc
        manifest["status"] = "delivery_unknown"
        with suppress(Exception):
            _write_json_atomic(manifest_path, manifest)
        await credit_ledger.mark_delivery_unknown(reservation, error=str(exc))
        log.error(
            "Marketplace video result uncertain job=%s task_id_saved=%s billing_exempt=%s error_type=%s",
            job_id, bool(manifest.get("task_id")), billing_exempt, type(exc).__name__,
        )
        raise VideoGenerationUncertainError(
            "Comet мог принять задачу, но готовый MP4 пока не подтверждён. Повторный запуск "
            "заблокирован. " + _billing_notice({"billing_exempt": billing_exempt})
            + " После перезапуска бот продолжит только по сохранённому ID Comet; "
            "если ID не сохранился, нужно сверить задачу у провайдера. Новый запрос "
            "автоматически не отправляется."
        ) from exc

    try:
        telegram_message = await _send_video(
            bot=bot, chat_id=chat_id, path=path, quote=quote
        )
        telegram_video = getattr(telegram_message, "video", None)
        if not await credit_ledger.mark_output_delivered(
            reservation,
            index=0,
            telegram_file_id=getattr(telegram_video, "file_id", None),
        ):
            raise RuntimeError("Видео отправлено, но статус доставки не записался.")
    except Exception as exc:
        await credit_ledger.mark_delivery_unknown(reservation, error=str(exc))
        raise VideoGenerationUncertainError(
            "MP4 сохранён, но доставка в Telegram не подтверждена. Списание пока не выполнено; "
            "после перезапуска бот повторит отправку сохранённого файла. Повторный запуск Comet заблокирован."
        ) from exc

    if not await credit_ledger.commit(reservation):
        raise VideoGenerationUncertainError(
            "MP4 отправлен, но фиксация списания не завершилась. Резерв останется до сверки; "
            "не запускайте задание повторно."
        )
    manifest["status"] = "delivered"
    with suppress(Exception):
        _write_json_atomic(manifest_path, manifest)
    return telegram_message


async def recover_video_deliveries(
    *,
    bot,
    ledger,
    provider_config: dict,
    artifact_dir: str = "/data/marketplace_jobs",
) -> int:
    """Resume known Comet task IDs or redeliver saved MP4s, never resubmit POST."""
    try:
        config = _provider_config(provider_config) if provider_config else None
    except ValueError as exc:
        log.error("Marketplace video recovery provider configuration is invalid: %s", exc)
        config = None
    recovered = 0
    for job in await ledger.recoverable_jobs():
        if job.metadata.get("media_type") != "video":
            continue
        reservation = _reservation(job)
        chat_id = job.metadata.get("chat_id")
        if job.status == "reserved":
            # The create request is only allowed after provider_started. A
            # leftover reserved job was interrupted before any Comet POST.
            released = await ledger.release(reservation)
            if released:
                if isinstance(chat_id, int):
                    with suppress(Exception):
                        await bot.send_message(
                            chat_id=chat_id,
                            text=(
                                "Создание ролика прервалось до отправки задания в Comet. "
                                + (
                                    "По безлимитному режиму списания не было: 0 кр. "
                                    "Можно получить новый расчёт и запустить ролик снова."
                                    if job.metadata.get("billing_exempt")
                                    else "Резерв средств отменён; можно получить новый расчёт и запустить ролик снова."
                                )
                            ),
                        )
                _update_recovered_draft(
                    ledger, job.user_id,
                    str(job.metadata.get("job_id") or ""), delivered=False,
                )
            continue
        if not isinstance(chat_id, int) or len(job.outputs) > 1:
            await ledger.mark_delivery_unknown(
                reservation, error="video recovery metadata is incomplete"
            )
            continue
        output = job.outputs[0] if job.outputs else None
        if output and output.delivered:
            if await ledger.commit(reservation):
                recovered += 1
                _update_recovered_draft(
                    ledger, job.user_id, str(job.metadata.get("job_id") or ""), delivered=True
                )
            continue
        try:
            directory = _job_directory(
                artifact_dir, str(job.metadata.get("job_id") or "")
            )
            manifest_path = directory / "seedance-task.json"
            saved_output_path = (
                Path(output.path)
                if output and Path(output.path).suffix.lower() == ".mp4"
                and Path(output.path).is_file()
                else None
            )
            canonical_video_path = directory / "01-product-ad.mp4"
            path = saved_output_path or (
                canonical_video_path
                if canonical_video_path.is_file()
                else manifest_path
            )
            manifest = {}
            if path.suffix.lower() != ".mp4" or not path.is_file():
                try:
                    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    manifest = {}
                raw_video_path = directory / "02-seedance-source.mp4"
                if raw_video_path.is_file() and raw_video_path.stat().st_size:
                    content = raw_video_path.read_bytes()
                else:
                    task_id = str(manifest.get("task_id") or "").strip()
                    if not task_id:
                        if not manifest.get("recovery_notice_sent"):
                            await bot.send_message(
                                chat_id=chat_id,
                                text=(
                                    "Comet мог принять задание, но его ID не сохранился. "
                                    "Бот не отправляет запрос повторно, чтобы не создать дубликат. "
                                    + _billing_notice(job.metadata)
                                    + " Без ID Comet автоматическое восстановление невозможно; "
                                    "нужно сверить статус задания."
                                ),
                            )
                            manifest["recovery_notice_sent"] = True
                            with suppress(Exception):
                                _write_json_atomic(manifest_path, manifest)
                        await ledger.mark_delivery_unknown(
                            reservation, error="Comet task ID missing; no saved source video"
                        )
                        continue
                    if config is None:
                        if not manifest.get("recovery_notice_sent"):
                            await bot.send_message(
                                chat_id=chat_id,
                                text=(
                                    "ID задачи Comet сохранён, но восстановление Seedance сейчас "
                                    "не настроено. Повторный запуск заблокирован. "
                                    + _billing_notice(job.metadata)
                                    + " После восстановления доступа бот продолжит эту задачу."
                                ),
                            )
                            manifest["recovery_notice_sent"] = True
                            with suppress(Exception):
                                _write_json_atomic(manifest_path, manifest)
                        await ledger.mark_delivery_unknown(
                            reservation, error="Comet credentials unavailable during recovery"
                        )
                        continue

                    manifest["task_id"] = task_id
                    manifest["status"] = "processing"

                    def persist_recovered_task_id(value: str) -> None:
                        manifest["task_id"] = str(value or task_id)
                        _write_json_atomic(manifest_path, manifest)

                    try:
                        content = await seedance_generate(
                            **config,
                            prompt="Resume the existing product-ad video task.",
                            seconds=int(manifest.get("duration_seconds") or job.metadata.get("duration_seconds") or 15),
                            aspect=str(manifest.get("aspect_ratio") or job.metadata.get("aspect_ratio") or "9:16"),
                            existing_task_id=task_id,
                            on_task_id=persist_recovered_task_id,
                        )
                    except Exception as exc:
                        manifest["status"] = "delivery_unknown"
                        with suppress(Exception):
                            _write_json_atomic(manifest_path, manifest)
                        if _is_definitive_provider_failure(exc):
                            if await ledger.mark_provider_failed(reservation, error=str(exc)):
                                _update_recovered_draft(
                                    ledger, job.user_id,
                                    str(job.metadata.get("job_id") or ""), delivered=False,
                                )
                                await bot.send_message(
                                    chat_id=chat_id,
                                    text=(
                                        "Seedance не смог завершить рекламный ролик. "
                                        "Списание отменено; можно создать новое задание."
                                    ),
                                )
                                continue
                        await ledger.mark_delivery_unknown(reservation, error=str(exc))
                        continue
                    _write_bytes_atomic(raw_video_path, content)
                voiceover_text = str(manifest.get("voiceover_text") or "").strip()
                if voiceover_text:
                    voiceover_path = await _ensure_russian_voiceover(
                        voiceover_text,
                        directory,
                        None,
                        int(manifest.get("duration_seconds") or job.metadata.get("duration_seconds") or 15),
                    )
                    content = await asyncio.to_thread(
                        _mux_russian_voiceover_sync, content, voiceover_path.read_bytes()
                    )
                path = _write_video_atomic(directory, content)
                manifest["status"] = "ready"
                _write_json_atomic(manifest_path, manifest)
                if not await ledger.record_output(
                    reservation, index=output.index if output else 0, path=str(path)
                ):
                    await ledger.mark_delivery_unknown(
                        reservation, error="recovered MP4 path could not be persisted"
                    )
                    continue

            duration_seconds = int(job.metadata.get("duration_seconds") or 15)
            if not output or not output.delivered:
                with path.open("rb") as video:
                    telegram_message = await bot.send_video(
                        chat_id=chat_id,
                        video=video,
                        caption=_video_caption(duration_seconds, recovered=True),
                        supports_streaming=True,
                    )
                telegram_video = getattr(telegram_message, "video", None)
                if not await ledger.mark_output_delivered(
                    reservation,
                    index=output.index if output else 0,
                    telegram_file_id=getattr(telegram_video, "file_id", None),
                ):
                    raise RuntimeError("Recovered Telegram delivery status was not persisted")
            if await ledger.commit(reservation):
                recovered += 1
                _update_recovered_draft(
                    ledger, job.user_id, str(job.metadata.get("job_id") or ""), delivered=True
                )
        except Exception as exc:
            await ledger.mark_delivery_unknown(reservation, error=str(exc))
    return recovered
