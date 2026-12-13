import ast
from pathlib import Path
import unittest
from neyronix_pricing import retail_credits

class CanonicalImageCostTests(unittest.TestCase):
    def test_exact_contract_cost(self):
        tree=ast.parse(Path("ops/apply_web_entitlements.py").read_text())
        replacements=[n.args[1].value for n in ast.walk(tree) if isinstance(n,ast.Call)
            and isinstance(n.func,ast.Attribute) and n.func.attr=="replace"
            and len(n.args)==2 and isinstance(n.args[0],ast.Name) and n.args[0].id=="cost_marker"
            and isinstance(n.args[1],ast.Constant)]
        self.assertEqual(len(replacements),1)
        for model,base,cost in [("gpt-image-2.6-flare","https://api.openai.com/v1/",0.08),
                ("gpt-image-2.6-flare","https://example.com/v1",0.04),
                ("other","https://api.openai.com/v1",0.04)]:
            ns={"IMAGES_MODEL":model,"IMAGES_BASE_URL":base,"_pricing_cost":lambda name,canonical:canonical}
            exec(replacements[0],ns)
            self.assertEqual(ns["IMG_COST_USD"],cost)
        self.assertEqual(retail_credits("0.08"),25)
