# -*- coding: utf-8 -*-
"""Quarter/year subscription invoices must pass the server amount check."""
from __future__ import annotations

import json
import types
import unittest

from neyrobot_prod import payments

TABLE = {
    "start": {"month": 599, "quarter": 1590, "year": 5990},
    "pro": {"month": 1990, "quarter": 5490, "year": 19900},
}


def _plan_payload_and_amount(tier: str, months: int):
    term = {1: "month", 3: "quarter", 12: "year"}.get(months, "month")
    return f"sub:{tier}:{months}", TABLE[tier][term], "t"


def runtime(with_builder: bool = True):
    mod = types.SimpleNamespace(
        SUBS_TIERS={"start": {"rub": 599}, "pro": {"rub": 1990}},
        _allowed_tier=None,
    )
    if with_builder:
        mod._plan_payload_and_amount = _plan_payload_and_amount
    return mod


class SubscriptionTermPrecheckoutTests(unittest.TestCase):
    def test_quarter_and_year_match_the_invoice_amount(self):
        mod = runtime()
        for tier in ("start", "pro"):
            for months in (1, 3, 12):
                payload, amount, _ = _plan_payload_and_amount(tier, months)
                self.assertEqual(payments._expected_precheckout(mod, payload), ("RUB", amount * 100))

    def test_json_payload_uses_the_same_amount(self):
        mod = runtime()
        payload = json.dumps({"tier": "start", "months": 3})
        orig = payments._allowed_tier
        payments._allowed_tier = lambda m, t: True
        try:
            self.assertEqual(payments._expected_precheckout(mod, payload), ("RUB", 1590 * 100))
        finally:
            payments._allowed_tier = orig

    def test_falls_back_to_monthly_price_times_months(self):
        mod = runtime(with_builder=False)
        self.assertEqual(payments._expected_precheckout(mod, "sub:pro:3"), ("RUB", 1990 * 3 * 100))

    def test_credit_topup_path_unchanged(self):
        mod = types.SimpleNamespace(_credit_pack_resolve=lambda c, r: (c, r) if (c, r) == (3000, 2790) else None)
        self.assertEqual(payments._expected_precheckout(mod, "topup:3000:2790"), ("RUB", 279000))
        self.assertIsNone(payments._expected_precheckout(mod, "topup:3000:2490"))


if __name__ == "__main__":
    unittest.main()
