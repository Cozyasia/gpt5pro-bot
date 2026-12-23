# -*- coding: utf-8 -*-
from __future__ import annotations

import os
import types
import unittest

from neyrobot_prod import commercial_numbers_v201 as commercial
from neyrobot_prod import credit_store_v201 as store


class CommercialNumbersV201Tests(unittest.TestCase):
    def test_stale_subscription_and_package_values_are_overwritten(self):
        mod = types.SimpleNamespace(
            BOT_TOKEN="token",
            SUBSCRIPTION_CREDITS={"start": 20, "pro": 120, "ultimate": 350},
            SUBS_TIERS={
                "start": {"credits": 20, "features": ["🪙 20 кредитов каждый месяц"]},
                "pro": {"credits": 120, "features": ["🪙 120 кредитов каждый месяц"]},
                "ultimate": {"credits": 350, "features": ["🪙 350 кредитов каждый месяц"]},
            },
        )
        self.assertTrue(commercial.patch_runtime(mod))
        self.assertEqual(mod.SUBSCRIPTION_CREDITS, commercial.CANONICAL_INCLUDED)
        self.assertEqual(mod.SUBS_TIERS["ultimate"]["credits"], 3500)
        self.assertIn("🪙 3500 кредитов каждый месяц", mod.SUBS_TIERS["ultimate"]["features"])
        self.assertEqual(mod.CREDIT_PACKAGES_RUB, store.packages_rub())

    def test_pack_prices_come_only_from_credit_store_catalog(self):
        saved = dict(os.environ)
        try:
            for key in list(os.environ):
                if key.startswith("CREDIT_PACK_"):
                    os.environ.pop(key)
            mod = types.SimpleNamespace(BOT_TOKEN="token")
            self.assertTrue(commercial.patch_runtime(mod))
            self.assertEqual(mod.CREDIT_PACKAGES_RUB, {1000: 990, 3000: 2790, 7000: 6290})
            self.assertEqual(store.resolve_pack(3000, 2790), (3000, 2790))
            self.assertEqual(store.resolve_pack(7000, 6290), (7000, 6290))
            self.assertIsNone(store.resolve_pack(3000, 2490))
            os.environ["CREDIT_PACK_MID_RUB"] = "2990"
            self.assertTrue(commercial.patch_runtime(mod))
            self.assertEqual(mod.CREDIT_PACKAGES_RUB[3000], 2990)
            self.assertEqual(store.resolve_pack(3000, 2990), (3000, 2990))
        finally:
            os.environ.clear()
            os.environ.update(saved)

    def test_main_has_no_hardcoded_pack_prices(self):
        from pathlib import Path
        text = (Path(__file__).resolve().parents[1] / "main.py").read_text(encoding="utf-8")
        for stale in ('"pay_pack_3000": (3000,', "{1000: 990, 3000:", 'CREDIT_PACK_MID_RUB", "2'):
            self.assertNotIn(stale, text)
        self.assertIn("from neyrobot_prod.credit_store_v201 import packages_rub", text)


if __name__ == "__main__":
    unittest.main()
