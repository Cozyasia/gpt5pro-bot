import unittest
from types import SimpleNamespace
from app.services.pricing_audit import audit

class PricingAuditTests(unittest.TestCase):
    def test_comparison_does_not_change_prices(self):
        packages=[{"credits":1000,"amount_rub":990},{"credits":3000,"amount_rub":2790},{"credits":7000,"amount_rub":6290}]
        remote={"packages":packages,"retail_references":{"suno":150,"seedance:default:4":120,"seedance:default:8":240},"credit_scale_v1":True}
        class Provider:
            available=True
            model_allowlist={'seedance-2-5'}
            def estimate_cost(self,request):
                if request.kind=="video":
                    assert request.payload["model_id"]=="comet:seedance-2-5"
                return SimpleNamespace(credits=55 if request.kind=="audio" else 45)
            def create(self,request):
                raise AssertionError("Never call provider")
        result=audit(remote,packages,{"audio":Provider(),"comet_video":Provider()})
        self.assertTrue(result["topup_packages_match"])
        self.assertFalse(result["paid_cutover_ready"])
        refs={item["reference"]:item for item in result["references"]}
        self.assertEqual(refs["suno"]["comparison"],"different")
        self.assertEqual(refs["seedance:default:8"]["telegram_credits"],240)
        self.assertEqual(refs["seedance:default:8"]["web_credits"],45)
        self.assertEqual(refs["seedance:default:8"]["web_model"],"seedance-2-5")
        self.assertFalse(refs["suno"]["equivalent_service_verified"])
        self.assertFalse(audit(remote,[{**p,"amount_rub":p["amount_rub"]+1} for p in packages],{})["topup_packages_match"])
        with self.assertRaises(ValueError):
            audit({**remote,"packages":[packages[0]]*3},packages,{})
