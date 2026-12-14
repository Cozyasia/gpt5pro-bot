from __future__ import annotations

import ipaddress
import logging
import os
import re
import time
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit

import httpx
from app.services.provider_media import download_provider_video
from app.providers.video_continue import ffmpeg
from app.providers.comet import CometVideoSubmissionUnknown

from app.providers.base import CostEstimate, ProviderCapabilities, ProviderRequest, ProviderResult


log = logging.getLogger(__name__)
_AUDIO_URL_KEYS = {
    "audio_url", "audiourl", "audio", "stream_url", "streamurl",
    "download_url", "downloadurl", "output_url", "outputurl",
}
_DIRECT_URL_KEYS = _AUDIO_URL_KEYS | {"url"}
_SUCCESS = {"completed", "succeeded", "success", "finished", "done", "ready"}
_FAILURE = {"failed", "fail", "error", "canceled", "cancelled", "rejected"}
_PRESET_PREFIXES = {
    "jingle": "Create a polished business advertising jingle. Duration 15-30 seconds unless specified. Catchy, brand-friendly, high production value.",
    "reels_intro": "Create a short intro or outro music bed for Reels and Shorts. Duration 5-20 seconds unless specified. Modern, hooky, social-media ready.",
    "background": "Create background music for video or presentation. Instrumental unless vocals are explicitly requested. Smooth mix, no harsh lead vocal.",
    "vocal_song": "Create a full song with vocals. Follow the requested language, vocal gender, genre, lyrics or theme, and mood.",
    "instrumental": "Create an instrumental track with no vocals. Follow the requested genre, tempo, mood, and use case.",
    "tropical_luxury": "Create luxury tropical house music for premium real-estate or travel content. Warm, elegant, high-end production. Instrumental unless vocals are requested.",
}


def _safe_https_url(value: str) -> bool:
    parsed = urlsplit(value)
    if parsed.scheme != "https" or not parsed.hostname:
        return False
    try:
        return ipaddress.ip_address(parsed.hostname).is_global
    except ValueError:
        return parsed.hostname.casefold() not in {"localhost", "localhost.localdomain"}


def _strings(value: Any, keys: set[str]) -> list[tuple[str,str]]:
    """One final audio resource per track, never a streaming preview or artwork.

    A completed Suno clip commonly contains both audio_url and stream_url.
    Prefer the former; a generic URL is accepted only with an audio extension.
    """
    found=[]
    priority=("audio_url","audiourl","download_url","downloadurl","audio","output_url","outputurl","url")
    def candidate(value,key):
        if not isinstance(value,str):
            return False
        url=value.strip()
        if not _safe_https_url(url):
            return False
        suffix=urlsplit(url).path.lower()
        if suffix.endswith((".m3u8",".jpg",".jpeg",".png",".webp",".gif",".mp4",".webm")):
            return False
        return key!="url" or suffix.endswith(".mp3")
    def walk(item,title=""):
        if isinstance(item,list):
            for child in item:walk(child,title)
            return
        if not isinstance(item,dict):
            return
        title=str(item.get("title") or item.get("name") or title).strip()
        normalized={str(k).casefold():v for k,v in item.items()}
        for key in priority:
            if key in keys and candidate(normalized.get(key),key):
                found.append((normalized[key].strip(),title))
                break
        for key,child in normalized.items():
            if isinstance(child,(dict,list)) and key not in {"metadata","image","images","cover","artwork","video","stream","stream_url","streamurl"}:
                walk(child,title)
    walk(value)
    seen=set()
    unique=[]
    for url,title in found:
        if url not in seen:
            seen.add(url)
            unique.append((url,title))
    return unique[:4]


def _task_id(value: Any) -> str:
    if isinstance(value, dict):
        for key in ("id", "task_id", "taskId", "request_id"):
            candidate = value.get(key)
            if isinstance(candidate, str) and candidate.strip():
                return candidate.strip()
        nested = value.get("data")
        if isinstance(nested, dict):
            return _task_id(nested)
        if isinstance(nested, str) and re.fullmatch(r"[A-Za-z0-9_.:-]{8,}", nested.strip()):
            return nested.strip()
    return ""


def _status(value: Any) -> str:
    if isinstance(value, dict):
        for key in ("status", "state", "task_status", "taskStatus"):
            candidate = value.get(key)
            if isinstance(candidate, str) and candidate.strip():
                return candidate.strip().casefold()
        nested = value.get("data")
        if isinstance(nested, dict):
            return _status(nested)
    return ""


class SunoTaskPending(RuntimeError):
    """Suno accepted a job, but the result still needs polling or downloading."""

    def __init__(self, provider_task_id: str, status: str, reason: str):
        self.provider_task_id = str(provider_task_id)
        self.status = str(status or "processing")
        super().__init__(f"Suno task {self.provider_task_id} is still unresolved (status={self.status}; {reason})")


class CometSunoClient:
    def __init__(
        self,
        api_key: str,
        base_url: str,
        model: str = "chirp-bluejay",
        create_path: str = "/suno/submit/music",
        status_path: str = "/suno/fetch/{id}",
        timeout_s: float = 600,
        poll_s: float = 5,
    ):
        aliases = {
            "suno": "chirp-bluejay", "suno-v4": "chirp-v4", "suno-v4.0": "chirp-v4",
            "suno-v4.5": "chirp-auk", "suno-4.5": "chirp-auk",
            "suno-v4.5+": "chirp-bluejay", "suno-4.5+": "chirp-bluejay",
            "suno-v5": "chirp-crow", "suno-5": "chirp-crow",
        }
        normalized_model = model.strip() or "chirp-bluejay"
        self.model = aliases.get(normalized_model.casefold(), normalized_model)
        self.api_key = api_key.strip()
        self.base_url = base_url.rstrip("/")
        self.create_path = create_path.strip() or "/suno/submit/music"
        self.status_path = status_path.strip() or "/suno/fetch/{id}"
        self.timeout_s = max(60.0, float(timeout_s))
        self.poll_s = max(1.0, float(poll_s))

    @property
    def available(self) -> bool:
        return bool(self.api_key)

    def generate(
        self,
        *,
        prompt: str,
        lyrics: str,
        preset: str,
        instrumental: bool,
        output_dir: str,
        task_id: str,
        provider_task_id: str = "",
        on_update: Callable[[dict[str, str]], None] | None = None,
    ) -> dict[str, Any]:
        if not self.available:
            raise RuntimeError("Suno через Comet не настроен")
        headers = {"Authorization": f"Bearer {self.api_key}", "Accept": "application/json"}

        def notify(remote_id: str, state: str) -> None:
            if not remote_id or on_update is None:
                return
            try:
                on_update({"provider_task_id": remote_id, "status": state or "processing"})
            except Exception as exc:
                raise SunoTaskPending(remote_id, state, "Не удалось сохранить статус внешней задачи") from exc

        remote_id = provider_task_id.strip()
        if remote_id and not re.fullmatch(r"[A-Za-z0-9_.:-]{1,160}",remote_id):
            raise CometVideoSubmissionUnknown()
        latest: Any = {}
        if remote_id:
            notify(remote_id, "resuming")
        else:
            prefix = _PRESET_PREFIXES.get(preset, "")
            description = "\n".join(part for part in (prefix, prompt.strip()) if part)
            create_payload: dict[str, Any] = {"mv": self.model, "gpt_description_prompt": description}
            if lyrics.strip():
                create_payload["prompt"] = lyrics.strip()
            if instrumental:
                create_payload.update({"prompt": "", "make_instrumental": True})
            paths = [self.create_path]

            response = None
            for index, path in enumerate(paths):
                try:
                    response = httpx.post(
                        f"{self.base_url}{path}", headers=headers, json=create_payload,
                        timeout=min(90.0, self.timeout_s), follow_redirects=False, trust_env=False,
                    )
                except httpx.HTTPError as exc:
                    # The POST may have been accepted even when its response was lost.
                    # Never submit the paid create operation a second time blindly.
                    raise CometVideoSubmissionUnknown() from exc
                if response.status_code == 404 and index + 1 < len(paths):
                    continue
                break
            if response is None:
                raise RuntimeError("Comet/Suno не вернул ответ на запрос")
            if response.status_code>=500 or response.status_code in {408,429} or 300<=response.status_code<400:
                raise CometVideoSubmissionUnknown()
            if response.status_code >= 400:
                raise RuntimeError(f"Comet/Suno отклонил запрос ({response.status_code})")
            try:
                latest = response.json()
            except ValueError as exc:
                raise CometVideoSubmissionUnknown() from exc
            tracks = _strings(latest, _DIRECT_URL_KEYS)
            remote_id = _task_id(latest)
            if not re.fullmatch(r"[A-Za-z0-9_.:-]{1,160}",remote_id):
                raise CometVideoSubmissionUnknown()
            notify(remote_id, _status(latest) or "queued")

        status_paths = [self.status_path]
        deadline = time.monotonic() + self.timeout_s
        current_status = "processing"
        while time.monotonic() < deadline:
            tracks = _strings(latest, _DIRECT_URL_KEYS)
            current_status = _status(latest) or current_status
            if tracks and current_status in _SUCCESS:
                return self._download_tracks(tracks, output_dir, task_id, self.model, remote_id)
            if current_status in _FAILURE:
                detail = ""
                if isinstance(latest, dict):
                    detail = str(latest.get("error") or latest.get("message") or "")
                raise RuntimeError(("Comet/Suno: генерация завершилась ошибкой. " + detail)[:500])
            time.sleep(self.poll_s)
            last_error = ""
            for path in status_paths:
                try:
                    response = httpx.get(
                        f"{self.base_url}{path}".format(id=remote_id), headers=headers,
                        timeout=min(60.0, self.timeout_s), follow_redirects=False, trust_env=False,
                    )
                    if response.status_code >= 400:
                        last_error = f"HTTP {response.status_code}"
                        continue
                    payload = response.json()
                    if isinstance(payload, dict):
                        latest = payload
                        break
                    last_error = "неожиданный формат статуса"
                except (httpx.HTTPError, ValueError) as exc:
                    last_error = type(exc).__name__
            current_status = _status(latest) or current_status
            notify(remote_id, current_status)
            if last_error and not isinstance(latest, dict):
                log.info("Suno status is temporarily unavailable: task_id=%s", task_id)
        raise SunoTaskPending(remote_id, current_status, "Истекло время ожидания результата; задача сохранена для продолжения")

    @staticmethod
    def _download_tracks(
        tracks: list[tuple[str, str]], output_dir: str, task_id: str, model: str, remote_id: str
    ) -> dict[str, Any]:
        directory = Path(output_dir).resolve()
        directory.mkdir(parents=True, exist_ok=True)
        results: list[dict[str, Any]] = []
        for index, (url, title) in enumerate(tracks[:4]):
            if not _safe_https_url(url):
                continue
            destination = directory / f"{task_id}-track-{index + 1}.mp3"
            temporary = destination.with_suffix(".mp3.tmp")
            try:
                total=download_provider_video(url,temporary,max_bytes=60_000_000,accept="audio/mpeg,audio/*,application/octet-stream")
                if total<1024:
                    raise ValueError("Incomplete audio")
                decoded=ffmpeg("-v","error","-xerror","-protocol_whitelist","file,pipe","-f","mp3","-i",temporary,"-map","0:a:0","-f","null","-",timeout=120)
                if decoded.returncode:
                    raise ValueError("Invalid MP3")
                with temporary.open("rb") as f: os.fsync(f.fileno())
                temporary.replace(destination)
            except (httpx.HTTPError, OSError, RuntimeError, ValueError, TimeoutError) as exc:
                temporary.unlink(missing_ok=True)
                log.warning("SUNO_DELIVERY_DIAGNOSTIC host=%s stage=%s exception=%s",urlsplit(url).hostname,"decode" if isinstance(exc,ValueError) and str(exc)=="Invalid MP3" else "download_or_validation",type(exc).__name__)
                raise SunoTaskPending(remote_id, "completed", "Не удалось сохранить результат; повторно проверим ту же задачу") from exc
            results.append({
                "path": str(destination),
                "name": destination.name,
                "title": title[:160] if title else f"Трек {index + 1}",
                "mime_type": "audio/mpeg",
            })
        if not results:
            raise SunoTaskPending(remote_id, "completed", "Генерация завершена, ожидается доступный MP3")
        return {"tracks": results, "model": model, "provider_task_id": remote_id}


class SunoMusicProvider:
    def __init__(self, client: CometSunoClient, *, credits: int = 55, data_dir: str = "/tmp/neyronix-data"):
        self.client = client
        self.credits = max(1, int(credits))
        self.data_dir = data_dir

    @property
    def available(self) -> bool:
        return self.client.available and os.getenv("SUNO_ENABLED", "1").strip().casefold() not in {"0", "false", "no", "off"}

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(frozenset({"audio", "music", "suno", "comet"}), "comet-suno")

    def estimate_cost(self, request: ProviderRequest) -> CostEstimate:
        self._validate(request.payload)
        return CostEstimate(self.credits, "comet-suno")

    @staticmethod
    def _validate(payload: dict[str, Any]) -> tuple[str, str, str, bool]:
        prompt = str(payload.get("prompt") or "").strip()
        lyrics = str(payload.get("lyrics") or "").strip()
        preset = str(payload.get("preset") or "custom").strip()
        instrumental = payload.get("instrumental") is True or preset == "instrumental"
        if not prompt and not lyrics:
            raise ValueError("Опишите идею или добавьте текст песни")
        if len(prompt) > 4000 or len(lyrics) > 4000:
            raise ValueError("Описание и текст песни должны быть короче 4000 символов")
        if preset not in {*_PRESET_PREFIXES, "custom"}:
            raise ValueError("Выберите музыкальный сценарий из списка")
        return prompt, lyrics, preset, instrumental

    def create(self, request: ProviderRequest) -> ProviderResult:
        prompt, lyrics, preset, instrumental = self._validate(request.payload)
        task_id = str(request.payload.get("task_id") or "").strip()
        user_id = str(request.payload.get("user_id") or "").strip()
        if not task_id or not user_id:
            raise ValueError("Не задан безопасный каталог сохранения аудио")
        progress = request.payload.get("provider_progress")
        provider_task_id = str(progress.get("provider_task_id") or "") if isinstance(progress, dict) else ""
        output = self.client.generate(
            prompt=prompt,
            lyrics=lyrics,
            preset=preset,
            instrumental=instrumental,
            output_dir=str(Path(self.data_dir) / "generated" / user_id / "audio"),
            task_id=task_id,
            provider_task_id=provider_task_id,
            on_update=request.on_provider_update,
        )
        return ProviderResult(output, {"kind": "audio", "model": self.client.model, "provider": "comet-suno"})


def suno_provider_from_env(comet_api_key: str, comet_base_url: str, timeout_s: float, data_dir: str) -> SunoMusicProvider:
    api_key = os.getenv("SUNO_API_KEY", "").strip() or comet_api_key
    base_url = os.getenv("SUNO_BASE_URL", "").strip() or comet_base_url
    return SunoMusicProvider(
        CometSunoClient(
            api_key=api_key,
            base_url=base_url,
            model=os.getenv("SUNO_MODEL", "chirp-bluejay"),
            create_path=os.getenv("SUNO_CREATE_PATH", "/suno/submit/music"),
            status_path=os.getenv("SUNO_STATUS_PATH", "/suno/fetch/{id}"),
            timeout_s=float(os.getenv("SUNO_TIMEOUT_S", str(timeout_s or 600))),
            poll_s=float(os.getenv("SUNO_POLL_DELAY_S", "5")),
        ),
        credits=int(os.getenv("WEB_SUNO_MUSIC_CREDITS", "55")),
        data_dir=data_dir,
    )
