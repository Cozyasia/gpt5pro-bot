import base64
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from app.providers.openai import OpenAIImageClient, normalize_generated_image
from app.providers.selfie import _extract_image_bytes, verified_image
from app.providers.images import ImageProvider
from app.providers.base import ProviderRequest
from app.services.image_smoke import synthetic_reference
from app.services.unified_tariffs import stage_plan, TariffUnavailable

class ImageDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.raw=synthetic_reference()
        self.encoded=base64.b64encode(self.raw).decode()
        self.response=SimpleNamespace(data=[SimpleNamespace(b64_json=self.encoded,url=None,revised_prompt=None)])
    def test_base64_and_url_delivery(self):
        self.assertEqual(normalize_generated_image(self.response.data[0]),"data:image/png;base64,"+self.encoded)
        self.assertEqual(normalize_generated_image(SimpleNamespace(url="https://example.com/image.png")),"https://example.com/image.png")
        for value in ("not-base64",base64.b64encode(b"not an image").decode()):
            with self.assertRaises(ValueError):
                normalize_generated_image(SimpleNamespace(b64_json=value))
    def test_image_creation_parameters(self):
        client=Mock()
        client.with_options.return_value=client
        client.images.generate.return_value=self.response
        adapter=OpenAIImageClient(client,"gpt-image-2.6-flare")
        self.assertTrue(adapter.generate("test")["url"].startswith("data:image/png"))
        self.assertEqual(client.images.generate.call_args.kwargs["extra_body"],{"quality":"medium","output_format":"png","complexity":"low"})
        client.with_options.assert_called_once_with(max_retries=0)
    def test_edit_actually_uses_reference(self):
        client=Mock()
        client.with_options.return_value=client
        client.images.edit.return_value=self.response
        adapter=ImageProvider(OpenAIImageClient(client,"gpt-image-2.6-flare"),"openai-images")
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"ref.png"
            path.write_bytes(self.raw)
            result=adapter.create(ProviderRequest("image",{"prompt":"test","reference_path":str(path),"mime_type":"image/png"}))
            self.assertTrue(result.output["url"].startswith("data:image/png"))
            self.assertEqual(client.images.edit.call_args.kwargs["image"][1],self.raw)
            client.images.generate.assert_not_called()
    def test_nano_extract_ignores_non_images_and_thoughts(self):
        payload={"candidates":[{"content":{"parts":[{"thought":True,"inlineData":{"data":self.encoded}},
            {"inlineData":{"data":base64.b64encode(b"garbage"*100).decode()}},{"inline_data":{"data":self.encoded}}]}}]}
        self.assertEqual(_extract_image_bytes(payload),(self.raw,"image/png"))
        self.assertIsNone(_extract_image_bytes({"data":base64.b64encode(b"garbage"*100).decode()}))
        with self.assertRaises(ValueError):
            verified_image(b"not image")
    def test_exact_tariffs(self):
        provider=SimpleNamespace(provider_name="openai-images",client=SimpleNamespace(model="gpt-image-2.6-flare",client=SimpleNamespace(base_url="https://api.openai.com/v1/")))
        stages,composite=stage_plan(provider,"image",{"asset_ids":["r"]})
        self.assertFalse(composite)
        self.assertEqual(stages[0].key,"image:openai:gpt-image-2.6-flare:1024x1024:medium:low:edit:job")
        provider.client.client.base_url="https://example.com/v1"
        with self.assertRaises(TariffUnavailable):
            stage_plan(provider,"image",{})
        nano=SimpleNamespace(provider_name="comet-nano-banana",client=SimpleNamespace(model="gemini-nano-banana-2.1",base_url="https://api.cometapi.com"))
        with patch.dict(os.environ,{"COMET_IMAGE_EDIT_PATH":"/v1beta/models/{model}:generateContent"}):
            self.assertEqual(stage_plan(nano,"selfie",{})[0][0].key,"image:comet:gemini-nano-banana-2.1:selfie-edit:job")
