"""Economic guard for the vocal clip price (pure calculation, no wallet, no network).

The provider rates below mirror main.py (SEEDANCE_COST_PER_SECOND_USD and
VOCAL_CLIP_KLING_LIPSYNC_COST_USD canonical floors). A source check keeps the
mirror honest. Real Comet billing must still be confirmed in the Comet dashboard.
"""
import os
import re
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SEEDANCE_PER_S = 0.2079
KLING_LIPSYNC = 0.07315
RUB_PER_USD = 100.0
PAYMENT_FEE = 0.05
SEEDANCE_720P_LIST_PER_S = 1.156 / 5  # CometAPI list price per 5 s at 720p (Sep 2026)
CLIPS = ((10, 1), (30, 3), (60, 6))  # (seconds, lip-sync jobs)
LEGACY_PACK_ENV = {
    "CREDIT_PACK_SMALL_CREDITS": "100", "CREDIT_PACK_SMALL_RUB": "990",
    "CREDIT_PACK_MID_CREDITS": "300", "CREDIT_PACK_MID_RUB": "2490",
    "CREDIT_PACK_BIG_CREDITS": "700", "CREDIT_PACK_BIG_RUB": "4990",
}


def _clean_env(extra=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith("CREDIT_PACK_")}
    env.update(extra or {})
    return env


def _price(cost_usd, extra_env=None):
    with patch.dict(os.environ, _clean_env(extra_env), clear=True):
        import neyronix_pricing as pricing
        from neyrobot_prod import credit_store_v201 as store
        credits = int(pricing.retail_credits(cost_usd))
        rub_per_credit = min(p.rub / p.credits for p in store.catalog())
    return credits, rub_per_credit


def _margin(revenue_rub, cost_usd):
    return 1 - (cost_usd * RUB_PER_USD) / (revenue_rub * (1 - PAYMENT_FEE))


class VocalClipPricingMarginTest(unittest.TestCase):
    def test_mirrored_rates_match_main_py(self):
        source = (ROOT / "main.py").read_text(encoding="utf-8")
        self.assertRegex(source, r"SEEDANCE_COST_PER_SECOND_USD = max\(0\.2079,")
        self.assertRegex(source, r"VEO_24S_KLING_LIPSYNC_COST_USD = max\(0\.07315,")

    def _check(self, extra_env):
        for seconds, jobs in CLIPS:
            estimate = round(max(4, seconds) * SEEDANCE_PER_S + jobs * KLING_LIPSYNC, 4)
            credits, rub_per_credit = _price(estimate, extra_env)
            revenue = credits * rub_per_credit
            with self.subTest(seconds=seconds, scenario="estimate"):
                self.assertGreaterEqual(_margin(revenue, estimate), 0.55)
            listed = round(seconds * SEEDANCE_720P_LIST_PER_S + jobs * KLING_LIPSYNC, 4)
            with self.subTest(seconds=seconds, scenario="720p list price"):
                self.assertGreaterEqual(_margin(revenue, listed), 0.45)
            with self.subTest(seconds=seconds, scenario="provider cost doubles"):
                self.assertGreater(_margin(revenue, estimate * 2), 0.0)

    def test_canonical_packs(self):
        self._check({})

    def test_legacy_pack_env_values_are_repaired(self):
        self._check(LEGACY_PACK_ENV)

    def test_price_never_below_two_times_cost(self):
        for seconds, jobs in CLIPS:
            estimate = round(max(4, seconds) * SEEDANCE_PER_S + jobs * KLING_LIPSYNC, 4)
            credits, _ = _price(estimate)
            self.assertGreaterEqual(credits, estimate * 2 * 100)


if __name__ == "__main__":
    unittest.main()
