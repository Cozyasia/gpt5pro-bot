"""Server-side stage pricing for verified Web generation rates.

Rate card values are operator-verified USD cost ceilings, not retail prices.
No fallback to old flat credits is permitted in strict mode. The shared
Telegram policy calculates retail credits from the sum of all stage costs.
No provider request, payment operation or wallet update is performed here.
"""
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import json
import os

from neyronix_pricing import retail_credits


class TariffUnavailable(ValueError):
    """No verified price exists for the exact generation parameters."""


@dataclass(frozen=True)
class Stage:
    key: str
    units: int = 1

    def __post_init__(self):
        if not isinstance(self.key, str) or not self.key or len(self.key) > 240:
            raise TariffUnavailable("Invalid stage")
        if type(self.units) is not int or not 1 <= self.units <= 10000:
            raise TariffUnavailable("Invalid stage units")


def _positive_cost(value):
    if isinstance(value, bool):
        raise TariffUnavailable("Invalid stage rate")
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise TariffUnavailable("Invalid stage rate") from exc
    if not result.is_finite() or not Decimal("0") < result <= Decimal("10000"):
        raise TariffUnavailable("Invalid stage rate")
    return result


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise TariffUnavailable("Duplicate rate key")
        result[key] = value
    return result


def load_rates(raw=None):
    if raw is None:
        raw = os.getenv("WEB_VERIFIED_STAGE_COSTS_USD", "{}")
    try:
        if len(raw) > 100000:
            raise TariffUnavailable("Rate card too large")
        data = json.loads(raw, object_pairs_hook=_unique_pairs)
        if not isinstance(data, dict):
            raise TariffUnavailable("Invalid rate card")
        return {Stage(key).key: _positive_cost(value) for key, value in data.items()}
    except (TypeError, ValueError, InvalidOperation) as exc:
        raise TariffUnavailable("Rate card unavailable") from exc


def quote(stages, rates, *, composite=False):
    stages = tuple(stages)
    if not stages or len(stages) > 32:
        raise TariffUnavailable("Invalid stage plan")
    try:
        cost = sum((_positive_cost(rates[s.key]) * s.units for s in stages), Decimal(0))
    except KeyError as exc:
        raise TariffUnavailable("Verified tariff missing") from exc
    try:
        price = int(retail_credits(cost, multiplier=Decimal("2.2" if composite else "2.0")))
    except (ValueError, ArithmeticError, TypeError) as exc:
        raise TariffUnavailable("Retail policy unavailable") from exc
    if not 0 < price <= 100000:
        raise TariffUnavailable("Retail quote out of range")
    return price


def video_stage(model, size, seconds, *, reference):
    if not isinstance(model, str) or not model or len(model) > 100:
        raise TariffUnavailable("Video model unavailable")
    if type(seconds) is not int or not 4 <= seconds <= 30:
        raise TariffUnavailable("Invalid video duration")
    if size not in ("854x480", "752x560", "640x640", "560x752", "480x854", "992x432",
                    "1280x720", "1112x834", "960x960", "834x1112", "720x1280", "1470x630",
                    "720x720", "1920x1080", "3840x2160"):
        raise TariffUnavailable("Video size has no verified tariff")
    return Stage(f"video:{model}:{size}:{'i2v' if reference else 't2v'}:second", seconds)


def image_stage(model, size, quality, *, reference):
    if not all(isinstance(v, str) and 0 < len(v) <= 100 for v in (model, size, quality)):
        raise TariffUnavailable("Image parameters unavailable")
    return Stage(f"image:{model}:{size}:{quality}:{'edit' if reference else 'create'}:job")


def model_id(payload):
    value = payload.get("model_id")
    if not isinstance(value, str) or not value:
        raise TariffUnavailable("Exact model unavailable")
    return value.removeprefix("comet:")


def stage_plan(provider, kind, payload, *, media_size=None):
    """Return exact stages from the actual configured adapter, never client price."""
    if kind == "video" and getattr(provider, "provider_name", "") == "comet-video":
        model = provider._provider_model(payload)
        return (video_stage(model, payload.get("size") or "1280x720",
                            payload.get("seconds") if payload.get("seconds") is not None else 5,
                            reference=bool(payload.get("asset_ids") or payload.get("reference_asset_id") or payload.get("reference_path"))),), False
    if kind == "video_continue":
        from app.providers.video_continue import MODEL, SECONDS
        return (video_stage(MODEL, media_size, SECONDS, reference=True),
                Stage("local:video-continue:assembly:job")), True
    if kind == "marketplace":
        from app.providers.marketplace import Output, _voiceover_config, marketplace_profile
        output = Output(str(payload.get("output") or ""))
        if output == Output.VIDEO:
            voice = _voiceover_config()
            if voice["provider"] == "openai" and voice.get("base_url", "").rstrip("/") != "https://api.openai.com/v1":
                raise TariffUnavailable("Custom speech endpoint has no verified tariff")
            tts_model = voice.get("model") or "speechkit"
            return (video_stage(provider.video_model, "720x1280", 15, reference=True),
                    Stage(f"tts:{voice['provider']}:{tts_model}:marketplace-1200chars:job"),
                    Stage("local:marketplace-video:assembly:job")), True
        size = marketplace_profile(str(payload.get("marketplace") or "")).provider_size
        shots = provider._shot_plan(output, payload.get("shot_roles", []))
        stages = tuple(image_stage(provider.model, size, "medium", reference=True) for _ in shots)
        return stages + (Stage("local:marketplace-images:assembly:job"),), True
    if kind == "music_clip":
        from app.providers.music_clip import MODEL, SIZES, SCENE_SECONDS
        size = "x".join(map(str, SIZES[payload["aspect"]]))
        return (video_stage(MODEL, size, SCENE_SECONDS, reference=bool(payload.get("asset_ids"))),
                video_stage(MODEL, size, SCENE_SECONDS, reference=True),
                Stage("local:music-clip:assembly:job")), True
    if kind in {"video_dub", "video_translate_lipsync", "video_lipsync"}:
        # Fixed ceilings for the actual validated input limits (10s / 60s),
        # not a client-supplied duration. Include all external stages.
        limit = 60 if kind == "video_dub" else 10
        stt = os.getenv("OPENAI_STT_MODEL", "whisper-1")
        from app.services.realtime_speech import enabled as realtime_enabled, MODEL as realtime_model
        tts = realtime_model if realtime_enabled() else os.getenv("OPENAI_TTS_MODEL", "tts-1")
        tts_provider = "openai-realtime" if realtime_enabled() else "openai"
        stages = []
        if not getattr(provider, "direct", False):
            stages.extend((Stage(f"stt:{stt}:translation-{limit}s:job"),
                           Stage(f"text:{provider.text_model}:translation-{limit}s:job")))
        stages.append(Stage(f"tts:{tts_provider}:{tts}:translation-{limit}s:job"))
        if getattr(provider, "lip_sync", False):
            stages.extend((Stage("video:kling:identify-face:job"),
                           Stage("video:kling:advanced-lip-sync:10s:job")))
        stages.append(Stage("local:translation:assembly:job"))
        return tuple(stages), True
    if kind == "image" and getattr(provider, "provider_name", "") == "openai-images":
        from app.providers.openai import IMAGE_SIZE, IMAGE_QUALITY, IMAGE_COMPLEXITY
        model = getattr(provider.client, "model", "")
        if not model.startswith("gpt-image-2.6-"):
            raise TariffUnavailable("Exact direct image model not verified")
        base = str(getattr(provider.client.client, "base_url", "")).rstrip("/")
        if base != "https://api.openai.com/v1":
            raise TariffUnavailable("Direct image tariff cannot apply to custom endpoint")
        reference = bool(payload.get("asset_ids") or payload.get("reference_asset_id") or payload.get("reference_path"))
        return (Stage(f"image:openai:{model}:{IMAGE_SIZE}:{IMAGE_QUALITY}:{IMAGE_COMPLEXITY}:{'edit' if reference else 'create'}:job"),), False
    if kind == "selfie" and getattr(provider, "provider_name", "") == "comet-nano-banana":
        model = provider.client.model
        if provider.client.base_url.rstrip("/") != "https://api.cometapi.com" or os.getenv("COMET_IMAGE_EDIT_PATH","/v1beta/models/{model}:generateContent").strip() != "/v1beta/models/{model}:generateContent":
            raise TariffUnavailable("Exact selfie endpoint not verified")
        return (Stage(f"image:comet:{model}:selfie-edit:job"),), False
    if kind == "image" and getattr(provider, "provider_name", "") == "comet-images":
        model = provider._provider_model(payload)
        return (image_stage(model, str(payload.get("size") or "1024x1024"),
                            str(payload.get("quality") or "low"),
                            reference=bool(payload.get("asset_ids") or payload.get("reference_asset_id") or payload.get("reference_path"))),), False
    if kind == "audio" and getattr(provider, "client", None) is not None and provider.capabilities().provider_name == "comet-suno":
        model = getattr(provider.client, "model", None)
        if not isinstance(model, str) or not model:
            raise TariffUnavailable("Music model unavailable")
        return (Stage(f"music:comet-suno:{model}:job"),), False
    # Other paths require exact provider usage limits (token caps, real media
    # duration, actual TTS/STT rates, etc.). They are not silently priced as
    # another model or through a generic flat-credit fallback.
    raise TariffUnavailable("Exact operation tariff not verified")


def price_for(provider, kind, payload, *, media_size=None, rates=None):
    stages, composite = stage_plan(provider, kind, payload, media_size=media_size)
    return quote(stages, load_rates() if rates is None else rates, composite=composite)


def mode():
    value = os.getenv("WEB_TARIFF_MODE", "legacy").strip().lower()
    if value not in {"legacy", "audit", "strict"}:
        raise TariffUnavailable("Invalid pricing mode")
    return value


def strict_scope(kind, payload):
    raw = os.getenv("WEB_TARIFF_STRICT_KINDS", "").strip()
    if not raw:
        return True
    scopes = {v.strip() for v in raw.split(",") if v.strip()}
    if not scopes:
        raise TariffUnavailable("Invalid tariff scope")
    if kind == "marketplace":
        specific = f"{kind}:{payload.get('output', '')}"
    elif kind == "image":
        specific = "image:" + (str(payload.get("model_id") or "").strip() or "openai-images")
    else:
        specific = kind
    return kind in scopes or specific in scopes


def effective_price(provider, kind, payload, legacy_credits, *, unlimited=False, media_size=None):
    """The same function is used at estimate, confirm and retry."""
    if unlimited:
        return 0
    selected = mode()
    if selected == "legacy":
        return legacy_credits
    strict = selected == "strict" and strict_scope(kind, payload)
    try:
        candidate = price_for(provider, kind, payload, media_size=media_size)
    except (ValueError, KeyError, TypeError, AttributeError, ArithmeticError, RuntimeError) as exc:
        if strict:
            raise TariffUnavailable("Тариф этой операции пока не подтверждён") from exc
        return legacy_credits
    return candidate if strict else legacy_credits
