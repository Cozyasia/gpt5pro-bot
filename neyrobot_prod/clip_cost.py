"""Provider cost of a phrase-cut music video (spec step 6), per location block.

Unit prices (USD): Kling 3.0 is billed per 5 s or 10 s take; Comet answered
"need $1.064" for a 10 s pro take on 20.12, so 5 s = $0.532 (verify in the
Comet log). Kling Avatar pro about $0.115 per second (published fal price,
verify at Comet). An identity keyframe (Gemini image) about $0.04.

A performance block = avatar for the whole block + one 5 s cutaway take +
two keyframes. A story block = one 5 s take per started 5 s + one keyframe
per take. The first keyframe (approved by the user) is counted once.
"""
from __future__ import annotations

import math

KLING_V3_5S_USD = 0.532
KLING_AVATAR_PER_S_USD = 0.115
KEYFRAME_USD = 0.04


def block_cost_usd(duration_s: float, performance: bool) -> float:
    if performance:
        return duration_s * KLING_AVATAR_PER_S_USD + KLING_V3_5S_USD + 2 * KEYFRAME_USD
    takes = max(1, math.ceil(round(duration_s, 3) / 5.0))
    return takes * (KLING_V3_5S_USD + KEYFRAME_USD)


def plan_cost_usd(blocks) -> float:
    """blocks = [(duration_s, is_performance), ...]."""
    return round(KEYFRAME_USD + sum(block_cost_usd(d, p) for d, p in blocks), 4)
