from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass
from typing import Any
import urllib.error
import urllib.request

import httpx


_FEATURE_LABELS = {
    "text-to-text": "Текстовый диалог",
    "image-to-text": "Анализ изображений",
    "pdf-to-text": "Документы PDF",
    "speech-to-text": "Распознавание речи",
    "video-to-text": "Анализ видео",
    "text-to-image": "Генерация изображений",
    "image-editing": "Редактирование изображений",
    "text-to-video": "Генерация видео",
    "image-to-video": "Видео из изображения",
    "video-editing": "Редактирование видео",
    "text-to-speech": "Синтез речи",
    "speech-to-speech": "Преобразование голоса",
    "video-to-audio": "Аудио из видео",
}


def _as_features(value: Any) -> tuple[str, ...]:
    if not isinstance(value, list):
        return ()
    return tuple(str(item).strip().lower() for item in value if str(item).strip())


def _as_endpoint_names(value: Any) -> tuple[str, ...]:
    if isinstance(value, dict):
        return tuple(str(item).strip() for item in value if str(item).strip())
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except (TypeError, ValueError, json.JSONDecodeError):
            return (value.strip(),) if value.strip() else ()
        return _as_endpoint_names(parsed)
    return ()


def _as_endpoint_paths(value: Any) -> tuple[str, ...]:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError, json.JSONDecodeError):
            return ()
    if not isinstance(value, dict):
        return ()
    paths: list[str] = []
    for spec in value.values():
        if isinstance(spec, dict):
            path = str(spec.get("path") or "").strip()
            if path:
                paths.append(path)
    return tuple(dict.fromkeys(paths))


def _category(model_type: str, features: tuple[str, ...]) -> str:
    normalized = model_type.strip().lower()
    if normalized in {"video", "audio", "image", "text"}:
        return normalized
    if normalized == "chat":
        return "text"
    if any("video" in feature for feature in features):
        return "video"
    if any(feature in {"text-to-speech", "speech-to-speech", "video-to-audio"} for feature in features):
        return "audio"
    if any(feature in {"text-to-image", "image-editing"} for feature in features):
        return "image"
    return "text"


def _input_types(category: str, features: tuple[str, ...]) -> tuple[str, ...]:
    result: list[str] = []
    if category == "text" or any("text" in feature for feature in features):
        result.append("text")
    if any("image" in feature for feature in features):
        result.append("image")
    if any("pdf" in feature or "document" in feature for feature in features):
        result.append("document")
    if any("speech" in feature or "audio" in feature for feature in features):
        result.append("audio")
    if any("video" in feature for feature in features):
        result.append("video")
    if not result:
        result.append("text" if category == "text" else category)
    return tuple(dict.fromkeys(result))


def _safe_pricing(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        return None
    # Keep only the compact public pricing fields. The catalog must never expose
    # provider credentials or arbitrary metadata returned by a gateway.
    allowed = {"currency", "input", "output", "per_request", "per_second", "ratio"}
    return {key: value[key] for key in allowed if key in value}


def _fetch_json(url: str, timeout_s: float) -> Any:
    """Fetch the public directory without requiring a provider API key.

    httpx is the normal path. The urllib fallback keeps catalog sync working in
    minimal hosting images where a SOCKS proxy helper is not installed.
    """
    try:
        response = httpx.get(
            url,
            timeout=timeout_s,
            follow_redirects=True,
            trust_env=False,
        )
        response.raise_for_status()
        return response.json()
    except (httpx.HTTPError, ImportError, OSError, ValueError) as first_error:
        try:
            request = urllib.request.Request(url, headers={"User-Agent": "NEYRONIX model catalog"})
            with urllib.request.urlopen(request, timeout=timeout_s) as response:
                return json.load(response)
        except (urllib.error.URLError, OSError, ValueError) as second_error:
            raise second_error from first_error


def _normalize(
    raw: dict[str, Any],
    *,
    web_text_models: frozenset[str] = frozenset(),
    web_image_models: frozenset[str] = frozenset(),
    web_image_edit_models: frozenset[str] = frozenset(),
    web_video_models: frozenset[str] = frozenset(),
    web_video_enabled: bool = True,
    api_key_configured: bool = False,
    web_text_credits: int = 2,
    web_image_credits: int = 12,
    web_video_credits: int = 45,
) -> dict[str, Any] | None:
    model_id = str(raw.get("id") or raw.get("code") or "").strip()
    if not model_id:
        return None
    name = str(raw.get("name") or model_id).strip()
    provider = str(raw.get("provider") or "CometAPI").strip()
    features = _as_features(raw.get("features"))
    category = _category(str(raw.get("model_type") or ""), features)
    endpoint_names = _as_endpoint_names(raw.get("endpoints"))
    endpoint_paths = _as_endpoint_paths(raw.get("endpoints"))
    capabilities = tuple(_FEATURE_LABELS.get(feature, feature) for feature in features)
    tags = tuple(dict.fromkeys((provider, *features)))
    text_room_candidate = (
        category == "text"
        and model_id in web_text_models
        and "openai-chat" in endpoint_names
    )
    image_room_candidate = (
        category == "image"
        and model_id in web_image_models
        and "/v1/images/generations" in endpoint_paths
    )
    image_edit_enabled = (
        category == "image"
        and model_id in web_image_edit_models
        and "/v1/images/edits" in endpoint_paths
    )
    video_room_candidate = (
        category == "video"
        and model_id in web_video_models
        and web_video_enabled
        and "/v1/videos" in endpoint_paths
        and any(path in endpoint_paths for path in ("/v1/videos/{id}", "/v1/videos/{task_id}"))
    )
    video_image_to_video_enabled = video_room_candidate and "image-to-video" in features
    room_candidate = text_room_candidate or image_room_candidate or video_room_candidate
    if image_room_candidate:
        room_credits = web_image_credits
    elif video_room_candidate:
        room_credits = web_video_credits
    else:
        room_credits = web_text_credits
    web_ready = room_candidate and api_key_configured
    if web_ready:
        status = "ready"
        channels = ["web"]
        delivery = "web"
        room_status = "ready"
        warning = None
        credits: int | None = max(1, int(room_credits))
    elif room_candidate:
        status = "not_configured"
        channels = ["web_pending"]
        delivery = "web_pending"
        room_status = "not_configured"
        warning = "Добавьте COMET_API_KEY на сервере, чтобы открыть эту Web-комнату."
        credits = max(1, int(room_credits))
    else:
        status = "catalog"
        channels = ["comet"]
        delivery = "comet_catalog"
        room_status = "catalog"
        warning = "Модель найдена в актуальном каталоге CometAPI. Web-комната подключается и проверяется отдельно."
        credits = None
    return {
        "id": f"comet:{model_id}",
        "name": name,
        "vendor": provider,
        "category": category,
        "kind": category,
        "description": str(raw.get("description") or f"{name} доступна через единый каталог CometAPI.").strip(),
        "input_types": list(_input_types(category, features)),
        "capabilities": list(capabilities),
        "tags": list(tags),
        "credits": credits,
        "status": status,
        "web_enabled": web_ready,
        "telegram_enabled": False,
        "channels": channels,
        "delivery": delivery,
        "provider_model": model_id,
        "source": "comet",
        "room_status": room_status,
        "warning": warning,
        "pricing": _safe_pricing(raw.get("pricing")),
        "comet_features": list(features),
        "comet_endpoints": list(endpoint_names),
        "comet_endpoint_paths": list(endpoint_paths),
        "image_edit_enabled": image_edit_enabled,
        "video_image_to_video_enabled": video_image_to_video_enabled,
    }


@dataclass
class CometCatalog:
    """Short-lived server-side mirror of CometAPI's public model directory."""

    enabled: bool = False
    url: str = "https://api.cometapi.com/api/models"
    ttl_s: float = 900.0
    max_items: int = 500
    include_hidden: bool = False
    timeout_s: float = 12.0
    allowlist: tuple[str, ...] = ()
    web_text_models: tuple[str, ...] = ()
    api_key_configured: bool = False
    web_text_credits: int = 2
    web_image_models: tuple[str, ...] = ()
    web_image_credits: int = 12
    web_image_edit_models: tuple[str, ...] = ()
    web_video_models: tuple[str, ...] = ()
    web_video_credits: int = 45
    web_video_enabled: bool = True

    def __post_init__(self) -> None:
        self._lock = threading.Lock()
        self._cached: list[dict[str, Any]] = []
        self._cached_at = 0.0
        self._cached_at_wall = 0.0
        self._remote_total: int | None = None
        self._last_error: str | None = None

    def _load(self) -> list[dict[str, Any]]:
        now = time.monotonic()
        if not self.enabled:
            return []
        if self._cached and now - self._cached_at < self.ttl_s:
            return self._cached
        with self._lock:
            now = time.monotonic()
            if self._cached and now - self._cached_at < self.ttl_s:
                return self._cached
            try:
                payload = _fetch_json(self.url, self.timeout_s)
                raw_items = payload.get("data", []) if isinstance(payload, dict) else []
                if not isinstance(raw_items, list):
                    raise ValueError("Comet catalog data is not a list")
                self._remote_total = int(payload.get("total") or len(raw_items)) if isinstance(payload, dict) else len(raw_items)
                normalized: list[dict[str, Any]] = []
                allowlist = set(self.allowlist)
                for raw in raw_items:
                    if not isinstance(raw, dict) or (raw.get("hidden") and not self.include_hidden):
                        continue
                    item = _normalize(
                        raw,
                        web_text_models=frozenset(self.web_text_models),
                        web_image_models=frozenset(self.web_image_models),
                        web_image_edit_models=frozenset(self.web_image_edit_models),
                        web_video_models=frozenset(self.web_video_models),
                        web_video_enabled=self.web_video_enabled,
                        api_key_configured=self.api_key_configured,
                        web_text_credits=self.web_text_credits,
                        web_image_credits=self.web_image_credits,
                        web_video_credits=self.web_video_credits,
                    )
                    if item is None:
                        continue
                    if allowlist and item["provider_model"] not in allowlist:
                        continue
                    normalized.append(item)
                self._cached = normalized[: max(1, self.max_items)]
                self._cached_at = time.monotonic()
                self._cached_at_wall = time.time()
                self._last_error = None
            except (httpx.HTTPError, urllib.error.URLError, ValueError, TypeError, json.JSONDecodeError, OSError, ImportError) as exc:
                self._last_error = str(exc)[:240]
            return self._cached

    def list_public_models(self, *, category: str = "", query: str = "") -> list[dict[str, Any]]:
        normalized_category = category.strip().lower()
        normalized_query = query.strip().lower()
        result: list[dict[str, Any]] = []
        for item in self._load():
            if normalized_category and item["category"] != normalized_category:
                continue
            haystack = " ".join((item["id"], item["name"], item["vendor"], item["description"], *item["tags"])).lower()
            if normalized_query and normalized_query not in haystack:
                continue
            result.append(item)
        return result

    def get_public_model(self, model_id: str) -> dict[str, Any] | None:
        normalized = model_id.strip()
        for item in self._load():
            if item["id"] == normalized or item["provider_model"] == normalized.removeprefix("comet:"):
                return item
        return None

    def metadata(self) -> dict[str, Any]:
        items = self._load()
        return {
            "enabled": self.enabled,
            "source": "cometapi-public-catalog",
            "url": self.url,
            "items": len(items),
            "remote_total": self._remote_total,
            "web_ready": sum(1 for item in items if item.get("status") == "ready"),
            "web_pending": sum(1 for item in items if item.get("status") == "not_configured"),
            "last_synced_at": self._cached_at_wall or None,
            "error": self._last_error,
        }
