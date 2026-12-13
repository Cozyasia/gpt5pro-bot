import io,os,json,tempfile,unittest
from unittest.mock import patch,Mock
from decimal import Decimal
from PIL import Image
from app.providers.selfie import SelfieProvider,CometSelfieClient
from app.services.selfie_acceptance_probe import exercise
from app.services.image_smoke import synthetic_reference

class SelfieAcceptanceTests(unittest.TestCase):
    def test_http_pipeline(self):
        client=Mock(spec=CometSelfieClient)
        client.available=True
        client.model="gemini-nano-banana-2.1"
        client.base_url="https://api.cometapi.com"
        buf=io.BytesIO()
        Image.new("RGB",(800,1000),"green").save(buf,format="JPEG")
        client.generate.return_value=(buf.getvalue(),"image/jpeg")
        provider=SelfieProvider(client,"comet-nano-banana")
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,{
            "DATA_DIR":tmp,"WEB_DURABLE_MEDIA_ENABLED":"0","WEB_TELEGRAM_ENTITLEMENTS_ENABLED":"0","WEB_SHARED_WALLET_OWNER_PILOT":"0","WEB_SHARED_WALLET_WRITE_ENABLED":"0",
            "WEB_TARIFF_MODE":"strict","WEB_TARIFF_STRICT_KINDS":"selfie",
            "WEB_VERIFIED_STAGE_COSTS_USD":json.dumps({"image:comet:gemini-nano-banana-2.1:selfie-edit:job":"0.15"})},clear=True),patch("neyronix_pricing.settlement_inputs",return_value=(Decimal("6290")/Decimal("7000"),Decimal("100"))):
            result=exercise(provider,tmp,synthetic_reference())
            self.assertTrue(result["success"])
            self.assertEqual(result["size"],[800,1000])
            self.assertEqual(client.generate.call_count,1)
            self.assertIn("Preserve the user's face identity",client.generate.call_args.args[1])
