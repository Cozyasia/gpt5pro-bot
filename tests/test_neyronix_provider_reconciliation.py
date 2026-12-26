import unittest
from ops.reconcile_provider_margin import reconcile

class ReconciliationTests(unittest.TestCase):
    def test_refunds_and_unmatched(self):
        charges=[dict(event_id="a",operation_id="x",cost_rub="50"),dict(event_id="b",operation_id="x",cost_rub="-10"),dict(event_id="c",operation_id="y",cost_rub="12")]
        orders=[dict(operation_id="x",net_revenue_rub="100")]
        result=reconcile(charges,orders)
        self.assertEqual(result["states"],{"healthy":1})
        self.assertEqual(result["unmatched_cost_rub"],"12")
        self.assertEqual(result["unmatched_provider_operations"],1)
        with self.assertRaises(ValueError):
            reconcile(charges+charges,orders)
    def test_critical(self):
        result=reconcile([dict(event_id="a",operation_id="x",cost_rub="80")],[dict(operation_id="x",net_revenue_rub="100")])
        self.assertEqual(result["states"],{"critical":1})
