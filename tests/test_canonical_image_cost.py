import ast
from pathlib import Path
import unittest
from neyronix_pricing import retail_credits

class CanonicalImageCostTests(unittest.TestCase):
    def test_exact_contract_cost(self):
        line=next(l for l in Path("main.py").read_text(encoding="utf-8").splitlines() if l.startswith("IMG_COST_USD = "))
        replacements=[line]
        for model,base,cost in [("gpt-image-2.6-flare","https://api.openai.com/v1/",0.08),
                ("gpt-image-2.6-flare","https://example.com/v1",0.04),
                ("other","https://api.openai.com/v1",0.04)]:
            ns={"IMAGES_MODEL":model,"IMAGES_BASE_URL":base,"_pricing_cost":lambda name,canonical:canonical}
            exec(replacements[0],ns)
            self.assertEqual(ns["IMG_COST_USD"],cost)
        self.assertEqual(retail_credits("0.08"),25)
