"""Environment-based rollout gates for marketplace generation."""
from __future__ import annotations

import os


def marketplace_video_generation_enabled() -> bool:
    """Enable paid marketplace video only when the runtime is ready.

    An explicit feature flag can opt a non-staging runtime in after review.
    When the flag is absent, only the marked staging runtime is eligible. This
    fallback avoids requiring another Render environment variable while the
    service is at its variable limit.
    """
    override = (os.getenv("MARKETPLACE_VIDEO_GENERATION_ENABLED") or "").strip()
    if override not in ("", "0", "1"):
        return False
    if override == "0":
        return False

    seedance_enabled = os.getenv("SEEDANCE_ENABLED", "1").strip().lower() not in {
        "0", "false", "no", "off"
    }
    ready = (
        os.getenv("MARKETPLACE_PAID_GENERATION_ENABLED", "0").strip() == "1"
        and bool((os.getenv("COMET_API_KEY") or "").strip())
        and seedance_enabled
    )
    if not ready:
        return False
    return override == "1" or os.getenv("NEYRONIX_STAGING", "0").strip() == "1"
