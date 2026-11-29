"""Observed Comet account costs, November 2026. Not a live provider tariff.
Only exact observed variants are supported; unverified variants fail closed.
"""
from decimal import Decimal
from neyronix_pricing import retail_credits

OBSERVED_COSTS = {
    ("seedance-2-5", "textGenerate", 4): Decimal("0.8316"),
    ("seedance-2-5", "textGenerate", 8): Decimal("1.6632"),
    ("seedance-2-5", "generate", 8): Decimal("1.6632"),
    ("kling_video", "image-to-video", 5): Decimal("0.399"),
    ("veo3.1-fast", "observed", 8): Decimal("0.64"),
}
KLING_IDENTIFY = Decimal("0.00665")
KLING_LIP_SYNC = Decimal("0.0665")

def observed_cost(model, mode, seconds):
    if isinstance(seconds, bool) or not isinstance(seconds, int):
        raise ValueError("Exact observed duration required")
    try:
        return OBSERVED_COSTS[(model, mode, seconds)]
    except KeyError as exc:
        raise ValueError("Provider cost not verified for this variant") from exc

def observed_quote(model, mode, seconds):
    return retail_credits(observed_cost(model, mode, seconds))

def composite_quote(costs):
    values = tuple(Decimal(str(c)) for c in costs)
    if not values or any(not c.is_finite() or c <= 0 for c in values):
        raise ValueError("All component costs must be verified and positive")
    return retail_credits(sum(values), multiplier=Decimal("2.2"))
