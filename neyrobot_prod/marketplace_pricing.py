"""Truthful marketplace quotes derived from provider calls and project pricing.

The service price is fixed before generation. Provider input-token cost varies,
so the configured per-call provider cost is a conservative budget that includes
the documented image output price and reference-image input allowance.
"""
from __future__ import annotations

from dataclasses import dataclass
from dataclasses import asdict
from decimal import Decimal, ROUND_UP
from typing import Callable

from .marketplace_generation import GenerationRequest
from .marketplace_studio import Output
from .marketplace_profiles import marketplace_profile


_OUTPUT_COUNTS = {
    Output.PHOTOS: (3, 3),
    Output.INFOGRAPHICS: (1, 2),
    Output.COMPLETE: (4, 5),
}


@dataclass(frozen=True)
class MarketplaceQuote:
    amount_cents: int
    credits: int
    provider_cost_usd: float
    retail_usd: float
    provider_image_count: int
    delivered_image_count: int
    selected_reference_count: int
    model: str
    quality: str
    media_type: str = "image"
    duration_seconds: int = 0

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, value: dict) -> "MarketplaceQuote":
        if not isinstance(value, dict):
            raise ValueError("Нет сохранённого расчёта стоимости.")
        try:
            fields = dict(value)
            fields.setdefault("media_type", "image")
            fields.setdefault("duration_seconds", 0)
            quote = cls(**{field: fields[field] for field in cls.__dataclass_fields__})
        except (KeyError, TypeError) as exc:
            raise ValueError("Сохранённый расчёт стоимости повреждён.") from exc
        if (
            not isinstance(quote.amount_cents, int)
            or isinstance(quote.amount_cents, bool)
            or quote.amount_cents <= 0
            or quote.credits <= 0
            or quote.provider_cost_usd <= 0
            or quote.retail_usd <= 0
            or quote.provider_image_count < 0
            or quote.delivered_image_count <= 0
            or not quote.model
            or quote.media_type not in {"image", "video"}
        ):
            raise ValueError("Сохранённый расчёт стоимости недействителен.")
        if quote.media_type == "image":
            if quote.provider_image_count <= 0 or quote.quality not in {"low", "medium", "high"} or quote.duration_seconds != 0:
                raise ValueError("Сохранённый расчёт изображения недействителен.")
        elif (
            quote.provider_image_count != 1
            or quote.delivered_image_count != 1
            or not 4 <= quote.duration_seconds <= 30
            or quote.quality != "medium"
        ):
            raise ValueError("Сохранённый расчёт видео недействителен.")
        return quote


def build_marketplace_quote_service(
    *,
    retail_usd: Callable[[float], float],
    usd_to_credits: Callable[[float], float],
    provider_cost_per_image_usd: float,
    model: str,
    quality: str,
    video_provider_cost_usd: Callable[[int], float] | None = None,
    video_model: str = "seedance",
):
    unit_cost = Decimal(str(provider_cost_per_image_usd))
    if not unit_cost.is_finite() or unit_cost <= 0:
        raise ValueError("Marketplace provider cost must be positive")
    if not model.strip() or quality not in {"low", "medium", "high"}:
        raise ValueError("Marketplace model and quality must be configured")

    async def quote_service(*, request: GenerationRequest, user_id: int) -> MarketplaceQuote:
        del user_id  # price does not vary by user
        media_type = "image"
        duration_seconds = 0
        quote_model = model.strip()
        quote_quality = quality
        if request.output == Output.VIDEO:
            if video_provider_cost_usd is None or not video_model.strip():
                raise ValueError("Расчёт видеогенерации пока не настроен.")
            duration_seconds = int(request.video_duration_seconds)
            try:
                provider_cost = Decimal(str(video_provider_cost_usd(duration_seconds)))
            except Exception as exc:
                raise ValueError("Не удалось рассчитать стоимость видео.") from exc
            if not provider_cost.is_finite() or provider_cost <= 0:
                raise ValueError("Стоимость видеогенерации недоступна.")
            provider_count, delivered_count = 1, 1
            media_type = "video"
            quote_model = video_model.strip()
            quote_quality = "medium"
        else:
            counts = _OUTPUT_COUNTS.get(request.output)
            if counts is None:
                raise ValueError("Неизвестный формат комплекта.")
            provider_count, delivered_count = counts
            profile = marketplace_profile(request.marketplace)
            width, height = (int(part) for part in profile.provider_size.split("x", 1))
            # Scale the conservative provider allowance with generated pixel area.
            area_multiplier = Decimal(width * height) / Decimal(1024 * 1024)
            provider_cost = unit_cost * area_multiplier * provider_count
        provider_cost_float = float(provider_cost)
        retail = Decimal(str(retail_usd(provider_cost_float)))
        if not retail.is_finite() or retail <= 0:
            raise ValueError("Pricing policy returned an invalid retail price")
        amount_cents = int((retail * 100).quantize(Decimal("1"), rounding=ROUND_UP))
        return MarketplaceQuote(
            amount_cents=amount_cents,
            credits=int(round(float(usd_to_credits(amount_cents / 100)))),
            provider_cost_usd=round(provider_cost_float, 4),
            retail_usd=amount_cents / 100,
            provider_image_count=provider_count,
            delivered_image_count=delivered_count,
            selected_reference_count=(
                min(1, len(request.reference_file_ids))
                if media_type == "video"
                else min(16, len(request.reference_file_ids))
            ),
            model=quote_model,
            quality=quote_quality,
            media_type=media_type,
            duration_seconds=duration_seconds,
        )

    return quote_service
