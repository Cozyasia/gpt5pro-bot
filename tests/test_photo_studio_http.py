import base64,json,os,tempfile,unittest
from types import SimpleNamespace
from unittest.mock import patch,Mock
from decimal import Decimal
from app.services.photo_studio_probe import exercise
from app.services.image_smoke import synthetic_reference
from app.services.photo_delivery import persist_native_image
from app.providers.openai import OpenAIImageClient
from app.providers.images import ImageProvider

class PhotoStudioTests(unittest.TestCase):
    def test_create_edit_http_contract(self):
        sdk=Mock()
        sdk.base_url="https://api.openai.com/v1/"
        sdk.with_options.return_value=sdk
        import io
        from PIL import Image
        buf=io.BytesIO()
        Image.new("RGB",(1024,1024),"blue").save(buf,format="PNG")
        img=SimpleNamespace(b64_json=base64.b64encode(buf.getvalue()).decode(),revised_prompt=None)
        response=SimpleNamespace(data=[img],usage=None)
        sdk.images.generate.return_value=response
        sdk.images.edit.return_value=response
        provider=ImageProvider(OpenAIImageClient(sdk,"gpt-image-2.6-flare"),"openai-images")
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ,{
            "DATA_DIR":tmp,"WEB_DURABLE_MEDIA_ENABLED":"0","WEB_TELEGRAM_ENTITLEMENTS_ENABLED":"0",
            "WEB_SHARED_WALLET_OWNER_PILOT":"0","WEB_SHARED_WALLET_WRITE_ENABLED":"0",
            "WEB_TARIFF_MODE":"strict","WEB_TARIFF_STRICT_KINDS":"image:openai-images",
            "WEB_VERIFIED_STAGE_COSTS_USD":json.dumps({
              "image:openai:gpt-image-2.6-flare:1024x1024:medium:low:create:job":"0.08",
              "image:openai:gpt-image-2.6-flare:1024x1024:medium:low:edit:job":"0.12"})},clear=True),patch("neyronix_pricing.settlement_inputs",return_value=(Decimal("6290")/Decimal("7000"),Decimal("100"))):
            self.assertTrue(exercise(provider,tmp)["success"])
            self.assertEqual(sdk.images.generate.call_count,1)
            self.assertEqual(sdk.images.edit.call_count,1)
            self.assertTrue(sdk.images.edit.call_args.kwargs["image"][1].startswith(b"\x89PNG"))
    def test_url_or_invalid_image_rejected(self):
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,{"DATA_DIR":tmp}):
            for value in ("https://example.com/image.png","data:image/png;base64,invalid","data:image/jpeg;base64,"+base64.b64encode(synthetic_reference()).decode()):
                with self.assertRaises((ValueError,OSError)):
                    persist_native_image({"url":value},1,"test","model")
