"""Fail-closed runtime bootstrap for product image generation.

This module does not create a wallet or guess a production database path.
The host application must explicitly supply a verified wallet ledger and
an async quote service whose prices are in USD cents.
"""
from __future__ import annotations

import os
from openai import OpenAI

from .marketplace_pricing import build_marketplace_quote_service
from .marketplace_usd_ledger import SQLiteUSDWalletLedger
from .marketplace_flags import marketplace_video_generation_enabled


_LEDGER_METHODS = (
    "reserve",
    "commit",
    "release",
    "mark_provider_started",
    "mark_provider_failed",
    "record_output",
    "mark_output_delivered",
    "mark_delivery_unknown",
    "recoverable_jobs",
)


def _marketplace_seedance_model(requested: str | None = None) -> str:
    configured = (os.getenv("SEEDANCE_MODEL") or "").strip()
    if configured:
        return configured
    requested = str(requested or "").strip()
    if not requested or requested == "seedance-2-5-260628":
        return "seedance-2-5"
    return requested


def configure_marketplace_runtime(bot_data, *, ledger=None, quote_service=None):
    """Inject verified dependencies; never enable billing implicitly."""
    bot_data.pop("marketplace_usd_ledger", None)
    bot_data.pop("marketplace_quote_service", None)
    bot_data.pop("marketplace_image_client", None)
    bot_data.pop("marketplace_video_provider", None)
    bot_data["marketplace_video_enabled"] = False

    if os.getenv("MARKETPLACE_PAID_GENERATION_ENABLED") != "1":
        return False
    if ledger is None or quote_service is None:
        raise RuntimeError("Marketplace billing requires verified wallet ledger and USD-cent quote service")
    if not callable(quote_service):
        raise TypeError("Marketplace quote service must be callable")
    if not all(callable(getattr(ledger, method, None)) for method in _LEDGER_METHODS):
        raise TypeError("Marketplace ledger does not implement the durable billing contract")
    # The host initializes and validates the production wallet before injection.
    api_key = (os.getenv("OPENAI_API_KEY") or "").strip()
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY is required for marketplace image generation")
    client = OpenAI(api_key=api_key, timeout=120, max_retries=0)
    bot_data["marketplace_usd_ledger"] = ledger
    bot_data["marketplace_quote_service"] = quote_service
    bot_data["marketplace_image_client"] = client
    bot_data["marketplace_image_model"] = (
        os.getenv("MARKETPLACE_IMAGE_MODEL") or "gpt-image-2"
    ).strip()
    bot_data["marketplace_image_quality"] = (
        os.getenv("MARKETPLACE_IMAGE_QUALITY") or "medium"
    ).strip()
    bot_data["marketplace_artifact_dir"] = (
        os.getenv("MARKETPLACE_ARTIFACT_DIR") or "/data/marketplace_jobs"
    ).strip()
    seedance_enabled = os.getenv("SEEDANCE_ENABLED", "1").strip().lower() not in {
        "0", "false", "no", "off"
    }
    # Keep provider credentials available to restart recovery even while new
    # video jobs are disabled. The separate runtime flag controls only UI and
    # new paid submissions.
    if seedance_enabled:
        comet_key = (os.getenv("COMET_API_KEY") or "").strip()
        if comet_key:
            fallbacks = [
                item.strip()
                for item in (os.getenv("SEEDANCE_MODEL_FALLBACKS") or "").split(",")
                if item.strip()
            ]
            model = _marketplace_seedance_model()
            if model and model not in fallbacks:
                fallbacks.insert(0, model)
            bot_data["marketplace_video_provider"] = {
                "api_key": comet_key,
                "base_url": (os.getenv("COMET_BASE_URL") or "https://api.cometapi.com").strip(),
                "model": model,
                "model_fallbacks": fallbacks,
                "create_path": (os.getenv("SEEDANCE_CREATE_PATH") or "/v1/videos").strip(),
            }
            bot_data["marketplace_video_enabled"] = (
                marketplace_video_generation_enabled()
            )
    return True


def initialize_marketplace_runtime(
    bot_data,
    *,
    db_path: str,
    retail_usd,
    usd_to_credits,
    video_provider_cost_usd=None,
    video_model: str = "seedance-2-5",
):
    """Build and inject production dependencies using host pricing functions."""
    # Draft persistence is independent from paid generation and keeps the wizard
    # routable across process restarts before a provider or wallet is involved.
    bot_data["marketplace_db_path"] = db_path
    if os.getenv("MARKETPLACE_PAID_GENERATION_ENABLED") != "1":
        return configure_marketplace_runtime(bot_data)
    model = (os.getenv("MARKETPLACE_IMAGE_MODEL") or "gpt-image-2").strip()
    quality = (os.getenv("MARKETPLACE_IMAGE_QUALITY") or "medium").strip()
    video_model = _marketplace_seedance_model(video_model)
    try:
        unit_cost = float(
            os.getenv("MARKETPLACE_PROVIDER_COST_PER_IMAGE_USD") or "0.35"
        )
    except (TypeError, ValueError) as exc:
        raise RuntimeError("Invalid marketplace provider cost") from exc

    ledger = SQLiteUSDWalletLedger(db_path)
    ledger.initialize()
    video_ready = (
        marketplace_video_generation_enabled()
    )
    quote_service = build_marketplace_quote_service(
        retail_usd=retail_usd,
        usd_to_credits=usd_to_credits,
        provider_cost_per_image_usd=unit_cost,
        model=model,
        quality=quality,
        video_provider_cost_usd=(
            video_provider_cost_usd
            if video_ready
            else None
        ),
        video_model=video_model,
    )
    return configure_marketplace_runtime(
        bot_data,
        ledger=ledger,
        quote_service=quote_service,
    )
