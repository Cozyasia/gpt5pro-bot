"""Seedance 2.5 integration helpers for the Video Studio layer.

The provider exposes an asynchronous video API. This module deliberately keeps
provider-specific details outside main.py so adding or changing model aliases
does not require another secret or another bot flow.
"""

from __future__ import annotations

import asyncio
import base64
import logging
import mimetypes
import re
from typing import Any, Callable, Iterable

import httpx


class SeedanceError(RuntimeError):
    """A provider or response-shape error that can be shown to the user."""


class SeedancePolicyRejection(SeedanceError):
    """Seedance explicitly rejected a scene during its content review."""


def _first_value(value: Any, keys: Iterable[str]) -> Any:
    if isinstance(value, dict):
        for key in keys:
            candidate = value.get(key)
            if candidate not in (None, ""):
                return candidate
        for nested in value.values():
            found = _first_value(nested, keys)
            if found not in (None, ""):
                return found
    elif isinstance(value, list):
        for nested in value:
            found = _first_value(nested, keys)
            if found not in (None, ""):
                return found
    return None


def _log_seedance_rejection(model, status, payload, api_key, seconds, size) -> None:
    """Log why Comet rejected one create attempt: no key, no prompt, no image."""
    try:
        code = str(_first_value(payload, ("code",)) or "") if payload else ""
        message = str(_first_value(payload, ("message", "detail", "error")) or "") if payload else ""
        if api_key:
            message = message.replace(api_key, "[redacted]")
        logging.getLogger("gpt-bot").warning(
            "seedance create rejected model=%s status=%s code=%s seconds=%s size=%s message=%s",
            model, status, code[:80], seconds, size, message[:300],
        )
    except Exception:  # diagnostics must never break the paid flow
        pass


def _model_candidates(model: str, fallbacks: Iterable[str] | None = None) -> list[str]:
    result: list[str] = []
    for candidate in [model, *(fallbacks or ())]:
        value = str(candidate or "").strip()
        if value and value not in result:
            result.append(value)
    return result or ["seedance-2-5-260628", "seedance-2-5"]


def _size_for_aspect(aspect: str) -> str:
    normalized = str(aspect or "9:16").strip().lower()
    return {
        "9:16": "720x1280",
        "16:9": "1280x720",
        "1:1": "1024x1024",
        "4:5": "1024x1280",
    }.get(normalized, "720x1280")


def _status(payload: Any) -> str:
    value = _first_value(payload, ("status", "state", "task_status"))
    return str(value or "").strip().lower()


def _video_url(payload: Any) -> str | None:
    value = _first_value(
        payload,
        ("video_url", "download_url", "output_url", "result_url", "url"),
    )
    return str(value) if value else None


def _video_bytes(payload: Any) -> bytes | None:
    value = _first_value(payload, ("video_base64", "file_base64", "base64"))
    if not value or not isinstance(value, str):
        return None
    try:
        return base64.b64decode(value)
    except Exception as exc:  # pragma: no cover - provider-specific fallback
        raise SeedanceError("Comet вернул некорректное base64-видео.") from exc


def _task_id(payload: Any) -> str | None:
    value = _first_value(
        payload,
        ("id", "task_id", "generation_id", "video_id", "request_id"),
    )
    return str(value) if value else None


def _is_success(status: str) -> bool:
    return status in {"completed", "complete", "succeeded", "success", "done", "finished", "ready"}


def _is_failure(status: str) -> bool:
    return status in {"failed", "failure", "error", "cancelled", "canceled", "rejected"}


async def seedance_generate(
    *,
    api_key: str,
    base_url: str,
    prompt: str,
    seconds: int,
    aspect: str = "9:16",
    model: str = "seedance-2-5-260628",
    model_fallbacks: Iterable[str] | None = None,
    reference_bytes: bytes | None = None,
    reference_name: str = "reference.jpg",
    reference_mime: str | None = None,
    create_path: str = "/v1/videos",
    timeout_s: float = 45.0,
    poll_interval_s: float = 2.5,
    max_wait_s: float = 1800.0,
    existing_task_id: str | None = None,
    on_task_id: Callable[[str], None] | None = None,
) -> bytes:
    """Submit one Seedance job and return the finished mp4 bytes.

    A known task can be resumed without sending another create request.  Model
    aliases are tried only after a definitive client-side rejection (4xx), when
    the provider did not create a task.  Once a request might have reached the
    provider, this function never submits another billable create request.
    """

    if not api_key:
        raise SeedanceError("Не задан COMET_API_KEY.")
    if not str(prompt or "").strip():
        raise SeedanceError("Пустой промпт для Seedance.")

    seconds = max(4, min(30, int(seconds or 10)))
    base = str(base_url or "https://api.cometapi.com").rstrip("/")
    endpoint = create_path if str(create_path).startswith("/") else f"/{create_path}"
    headers = {"Authorization": f"Bearer {api_key}", "Accept": "application/json"}
    mime = reference_mime or mimetypes.guess_type(reference_name)[0] or "image/jpeg"

    async with httpx.AsyncClient(timeout=timeout_s, follow_redirects=True) as client:
        created: Any = None
        task_id = str(existing_task_id or "").strip()
        last_error = ""
        if not task_id:
            for candidate in _model_candidates(model, model_fallbacks):
                data = {
                    "model": candidate,
                    "prompt": str(prompt).strip(),
                    "seconds": str(seconds),
                    "size": _size_for_aspect(aspect),
                }
                files = None
                if reference_bytes:
                    files = {
                        "input_reference": (
                            reference_name,
                            reference_bytes,
                            mime,
                        )
                    }
                try:
                    response = await client.post(
                        f"{base}{endpoint}",
                        headers=headers,
                        data=data,
                        files=files,
                    )
                except httpx.HTTPError as exc:
                    raise SeedanceError(
                        "Не подтверждён результат запуска Seedance; повторная отправка отключена, "
                        "чтобы не создать дубликат."
                    ) from exc
                if response.status_code >= 500:
                    # Recover an upstream task ID if a gateway reports 5xx after
                    # accepting the request. Never submit another billable create.
                    try:
                        error_payload = response.json()
                    except ValueError:
                        error_payload = None
                    recovered_id = _first_value(error_payload, ("task_id", "generation_id", "video_id")) if error_payload else None
                    if recovered_id:
                        created = {"task_id": recovered_id}
                        break
                    # CometAPI uses 503 for a definitive model routing rejection.
                    # No channel means no generation was accepted; try next alias.
                    provider_code = str(_first_value(error_payload, ("code",)) or "").lower()
                    provider_message = str(_first_value(error_payload, ("message",)) or "").lower()
                    if provider_code == "model_not_found" and (
                        "no available channel" in provider_message
                        or "requested model is temporarily unavailable" in provider_message
                    ):
                        last_error = f"CometAPI cannot route model {candidate}"
                        _log_seedance_rejection(candidate, response.status_code, error_payload, api_key, seconds, data.get("size"))
                        continue
                    # Report a bounded, sanitized upstream error for diagnosis.
                    detail = str(_first_value(error_payload, ("message", "detail", "error", "code")) or response.text[:240])
                    detail = detail.replace(api_key, "[redacted]")[:240]
                    raise SeedanceError(
                        f"Seedance вернул {response.status_code} (model={candidate}, endpoint={endpoint}, detail={detail}); идентификатор задачи "
                        "не получен. Повторная отправка отключена, чтобы не создать дубликат."
                    )
                if response.status_code >= 400:
                    # A moderation/privacy rejection is independent of model alias.
                    # Never resend the same personal image to another provider channel.
                    try:
                        error_payload = response.json()
                    except ValueError:
                        error_payload = None
                    error_code = str(_first_value(error_payload, ("code",)) or "")
                    if "SensitiveContentDetected" in error_code or "PrivacyInformation" in error_code:
                        raise SeedanceError(
                            "Провайдер Seedance отклонил входной кадр при проверке "
                            f"изображения ({error_code}). Песня сохранена; повторная "
                            "отправка этого кадра на другие каналы отключена."
                        )
                    last_error = f"{response.status_code}: {response.text[:500]}"
                    _log_seedance_rejection(candidate, response.status_code, error_payload, api_key, seconds, data.get("size"))
                    continue
                try:
                    created = response.json()
                except ValueError as exc:
                    raise SeedanceError(
                        "Seedance принял запрос, но вернул некорректный ответ; повторная отправка отключена."
                    ) from exc
                break

            if created is None:
                raise SeedanceError(f"Не удалось запустить Seedance через Comet: {last_error}")

            immediate = _video_bytes(created)
            if immediate:
                return immediate
            immediate_url = _video_url(created)
            task_id = _task_id(created) or ""
            if immediate_url:
                return await _download_video(client, immediate_url, headers)
            if not task_id:
                raise SeedanceError("Comet не вернул идентификатор задачи Seedance.")
            if callable(on_task_id):
                on_task_id(task_id)

        started = asyncio.get_running_loop().time()
        while True:
            if asyncio.get_running_loop().time() - started > max_wait_s:
                raise SeedanceError("Seedance не завершил задачу за отведённое время.")

            payload = None
            for status_path in (f"/v1/videos/{task_id}", f"/v1/tasks/{task_id}"):
                try:
                    response = await client.get(f"{base}{status_path}", headers=headers)
                    if response.status_code < 400:
                        payload = response.json()
                        break
                except (httpx.HTTPError, ValueError):
                    continue

            if payload is None:
                await asyncio.sleep(poll_interval_s)
                continue

            status = _status(payload)
            raw = _video_bytes(payload)
            if raw:
                return raw
            url = _video_url(payload)
            if url and (_is_success(status) or not status):
                return await _download_video(client, url, headers)
            if _is_failure(status):
                detail = _first_value(payload, ("error", "message", "detail"))
                code = str(_first_value(detail, ("code",)) or _first_value(payload, ("code",)) or "")
                if "PolicyViolation" in code or "SensitiveContentDetected" in code:
                    raise SeedancePolicyRejection(
                        "Seedance отклонил сцену на проверке контента; провайдер не указал точную причину. "
                        "Кредиты не списаны, автоматический повтор отключён. "
                        f"Код провайдера: {code or 'policy'}."
                    )
                raise SeedanceError(f"Seedance завершился с ошибкой: {detail or status}.")

            await asyncio.sleep(poll_interval_s)


async def _download_video(
    client: httpx.AsyncClient,
    url: str,
    headers: dict[str, str],
) -> bytes:
    response = await client.get(url, headers=headers)
    response.raise_for_status()
    content = response.content
    if not content:
        raise SeedanceError("Comet вернул пустой видеофайл.")
    return content


_CAPTION_LINE = re.compile(r"^\s*(?:ТИТРЫ|ТИТР|CAPTIONS?|ON[- ]SCREEN TEXT)\s*:", re.IGNORECASE)
_CAPTION_INLINE = re.compile(r"(?im)[ \t]*(?:ТИТРЫ|ТИТР|CAPTIONS?)\s*:\s*\d{1,3}\s*[-–—]\s*\d{1,3}\s*\|[^\n]*")

def _visual_only(value: Any) -> str:
    text = str(value or "")
    text = _CAPTION_INLINE.sub("", text)
    return "\n".join(line for line in text.splitlines() if not _CAPTION_LINE.match(line)).strip()

def seedance_scene_prompt(scene: Any, base_prompt: str) -> str:
    """Create original clean footage; keep timed captions for FFmpeg only."""
    fields = [
        ("action", getattr(scene, "action", "")),
        ("camera", getattr(scene, "camera", "")),
        ("dialogue", getattr(scene, "dialogue", "")),
        ("sound", getattr(scene, "sound", "")),
        ("visual", getattr(scene, "visual", "")),
        ("start_state", getattr(scene, "start_state", "")),
        ("end_state", getattr(scene, "end_state", "")),
    ]
    details = "\n".join(f"{label}: {_visual_only(value)}" for label, value in fields if _visual_only(value))
    return (
        f"{_visual_only(base_prompt)}\n"
        "Create one original, self-contained vertical advertising scene. "
        "Maintain continuity of characters, props, lighting and product identity. "
        "No visible typography, captions, watermarks, logos or readable UI; "
        "all on-screen titles will be added during final editing.\n"
        f"{details}"
    ).strip()
