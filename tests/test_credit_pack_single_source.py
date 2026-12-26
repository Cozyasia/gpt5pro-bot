# -*- coding: utf-8 -*-
"""Credit pack prices have one source: neyronix_pricing.CREDIT_PACKAGES."""
from __future__ import annotations

import re
import unittest
from pathlib import Path

import neyronix_pricing

ROOT = Path(__file__).resolve().parents[1]


class CreditPackSingleSourceTests(unittest.TestCase):
    def test_owner_chosen_prices(self):
        self.assertEqual(neyronix_pricing.credit_packages_rub(), {1000: 990, 3000: 2790, 7000: 6290})

    def test_payment_modules_read_the_pricing_module(self):
        from neyrobot_prod import payments, shared_topup
        self.assertEqual(payments.MARKETPLACE_TOPUP_PACKAGES_RUB, neyronix_pricing.credit_packages_rub())
        self.assertEqual(shared_topup.PACKAGES, neyronix_pricing.credit_packages_rub())

    def test_no_hardcoded_pack_prices_left_in_code(self):
        stale = re.compile(r"\b(?:3000|7000)\s*[:,]\s*(?:2790|6290|2490|4990)\b")
        offenders = []
        for path in [ROOT / "main.py", *(ROOT / "neyrobot_prod").glob("*.py")]:
            text = path.read_text(encoding="utf-8")
            if stale.search(text):
                offenders.append(path.name)
        self.assertEqual(offenders, [])
        main_text = (ROOT / "main.py").read_text(encoding="utf-8")
        self.assertNotIn('os.environ.get("CREDIT_PACK_MID_RUB"', main_text)
        self.assertIn("from neyronix_pricing import credit_packages_rub", main_text)


if __name__ == "__main__":
    unittest.main()
