import unittest
from decimal import Decimal
from unittest.mock import patch
from neyronix_margin_monitor import classify_margin
from neyronix_subscription_economics import audit_subscription

class MarginMonitorTests(unittest.TestCase):
    def test_thresholds(self):
        for cost, state in [(40,"healthy"),(45,"below_target"),(50,"warning"),(55,"warning"),(56,"critical"),(110,"critical")]:
            self.assertEqual(classify_margin(100,cost)["state"],state)
        self.assertEqual(classify_margin(0,1)["state"],"unfunded_cost")
        self.assertEqual(classify_margin(0,0)["state"],"no_revenue")
    def test_invalid(self):
        for value in ("NaN","Infinity",-1):
            with self.assertRaises(ValueError):
                classify_margin(100,value)
    @patch("neyronix_subscription_economics.settlement_inputs", return_value=(Decimal("0.8985714285714286"),Decimal("100")))
    def test_subscription_budget(self, mock):
        self.assertTrue(audit_subscription(49900,42000,0)["passes"])
        self.assertFalse(audit_subscription(49900,42000,10000)["passes"])
