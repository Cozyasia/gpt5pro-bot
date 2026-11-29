from decimal import Decimal
import unittest
from neyronix_pricing import credits_from_usd, retail_credits, public_quote


class PricingPolicyTests(unittest.TestCase):
    def test_markup(self):
        self.assertEqual(retail_credits("1"), Decimal("295"))
        self.assertEqual(retail_credits("0.10"), Decimal("30"))
        self.assertEqual(retail_credits("0.01"), Decimal("5"))
        self.assertEqual(retail_credits("0"), Decimal("0"))

    def test_margin_floor(self):
        from neyronix_pricing import CREDIT_PACKAGES
        for cost in map(Decimal, ("0.01", "0.399", "0.8316", "1.6632", "100")):
            price = retail_credits(cost)
            for _, credits, rub in CREDIT_PACKAGES:
                net = price * Decimal(rub) / Decimal(credits) * Decimal("0.95")
                self.assertGreaterEqual(1 - cost * 100 / net, Decimal("0.60"))
                self.assertGreaterEqual(1 - cost * 115 / net, Decimal("0.45"))
            self.assertEqual(retail_credits(cost, multiplier=1), price)

    def test_wallet_conversion(self):
        self.assertEqual(credits_from_usd("25"), Decimal("2500"))

    def test_public_quote_has_no_internal_cost(self):
        quote = public_quote(model="gen4.5", mode="image-to-video", duration=8, provider_cost_usd="1.2")
        self.assertEqual(quote["price_credits"], "355")
        self.assertNotIn("provider_cost_usd", quote)
        self.assertNotIn("markup", quote)

    def test_invalid_inputs(self):
        for value in ("-1", "NaN", "Infinity"):
            with self.assertRaises(ValueError):
                retail_credits(value)


if __name__ == "__main__":
    unittest.main()
