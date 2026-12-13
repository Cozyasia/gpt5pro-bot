import unittest
from types import SimpleNamespace
from unittest.mock import patch
from app.services.image_usage import usage_summary
from app.services.model_catalog import get_model_definition

class ImageUsageTests(unittest.TestCase):
    def test_direct_cost(self):
        row=usage_summary("openai","gpt-image-2.6-flare","create",
            {"usage":{"input_tokens":26,"output_tokens":1449,
                       "input_tokens_details":{"text_tokens":26,"image_tokens":0}}})
        self.assertEqual(row["estimated_cost_usd"],"0.0436")
    def test_missing_breakdown_conservative(self):
        row=usage_summary("openai","gpt-image-2.6-flare","edit",{"usage":{"input_tokens":100,"output_tokens":200}})
        self.assertEqual(row["estimated_cost_usd"],"0.0068")
    def test_gemini_usage(self):
        row=usage_summary("comet","gemini-nano-banana-2.1","selfie-edit",
             {"usageMetadata":{"promptTokenCount":1000,"candidatesTokenCount":1200,"thoughtsTokenCount":100}})
        self.assertEqual(row["estimated_cost_usd"],"0.009")
    def test_unknown_and_missing_usage(self):
        self.assertIsNone(usage_summary("openai","arbitrary","create",{}))
        row=usage_summary("comet","gpt-image-2.6-sunburst","edit",{"data":[{"b64_json":"secret"}]})
        self.assertIsNone(row["estimated_cost_usd"])
        self.assertNotIn("secret",str(row))
    def test_catalog_runtime_model(self):
        p=SimpleNamespace(available=True,client=SimpleNamespace(model="gpt-image-2.6-flare"),estimate_cost=lambda request:SimpleNamespace(credits=10))
        with patch("app.services.unified_tariffs.effective_price",return_value=25):
            item=get_model_definition("openai-images").public({"image":p})
        self.assertEqual(item["provider_model"],"gpt-image-2.6-flare")
        self.assertEqual(item["credits"],25)
