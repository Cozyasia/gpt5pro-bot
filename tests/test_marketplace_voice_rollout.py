import json
import os
import unittest
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from app.providers.marketplace import _voiceover_config, _create_voiceover, _voice_fit_filter
from app.services.unified_tariffs import strict_scope, effective_price, price_for

class MarketplaceVoiceRolloutTests(unittest.TestCase):
    def setUp(self):
        self.rates={"video:seedance-2-5:720x1280:i2v:second":"0.2079",
            "tts:openai-realtime:gpt-realtime-2.1-mini:marketplace-1200chars:job":"0.10",
            "local:marketplace-video:assembly:job":"0.10",
            "image:openai:gpt-image-2.6-flare:1024x1024:medium:low:create:job":"0.08",
            "image:openai:gpt-image-2.6-flare:1024x1024:medium:low:edit:job":"0.12",
            "image:comet:gemini-nano-banana-2.1:selfie-edit:job":"0.15",
            "image:gpt-image-2.6-sunburst:1200x1600:medium:edit:job":"0.12",
            "image:gpt-image-2.6-sunburst:1200x1200:medium:edit:job":"0.12",
            "local:marketplace-images:assembly:job":"0.03"}
        self.env=patch.dict(os.environ,{"MARKETPLACE_TTS_PROVIDER":"openai-realtime",
            "OPENAI_TTS_KEY":"test-key","OPENAI_TTS_BASE_URL":"https://api.openai.com/v1",
            "WEB_SPEECH_MODE":"legacy","WEB_TARIFF_MODE":"strict",
            "WEB_TARIFF_STRICT_KINDS":"video,audio,video_continue,marketplace:video,image:openai-images,selfie",
            "WEB_VERIFIED_STAGE_COSTS_USD":json.dumps(self.rates)})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.settle=patch("neyronix_pricing.settlement_inputs",return_value=(Decimal("6290")/Decimal("7000"),Decimal("100")))
        self.settle.start()
        self.addCleanup(self.settle.stop)

    def test_marketplace_voice_independent_of_global_speech(self):
        config=_voiceover_config()
        self.assertEqual(config["provider"],"openai-realtime")
        self.assertNotIn("api_key",config)
        with patch("app.services.realtime_speech.realtime_speech",return_value=b"mp3") as mock:
            self.assertEqual(_create_voiceover("Привет",config),b"mp3")
            mock.assert_called_once_with("Привет",config["voice"],advertising=True)

    def test_fit_does_not_cut_last_words(self):
        self.assertIn("atempo=1.037037",_voice_fit_filter(15.4,15))
        self.assertIn("atempo=1.000000",_voice_fit_filter(10,15))
        for duration in (0,float("nan"),20):
            with self.assertRaises(ValueError):
                _voice_fit_filter(duration,15)

    def test_marketplace_paid_video_and_unlimited(self):
        provider=SimpleNamespace(video_model="seedance-2-5")
        p={"output":"video"}
        self.assertEqual(effective_price(provider,"marketplace",p,45),975)
        self.assertEqual(effective_price(provider,"marketplace",p,45,unlimited=True),0)

    def test_native_scope_and_image_prices(self):
        self.assertTrue(strict_scope("image",{}))
        self.assertTrue(strict_scope("image",{"model_id":"openai-images"}))
        self.assertFalse(strict_scope("image",{"model_id":"comet:qwen-image-3.0"}))
        p=SimpleNamespace(provider_name="openai-images",client=SimpleNamespace(model="gpt-image-2.6-flare",
            client=SimpleNamespace(base_url="https://api.openai.com/v1/")))
        self.assertEqual(effective_price(p,"image",{},10),25)
        self.assertEqual(effective_price(p,"image",{"asset_ids":["r"]},10),40)
        self.assertEqual(effective_price(p,"image",{},10,unlimited=True),0)
        nano=SimpleNamespace(provider_name="comet-nano-banana",
            client=SimpleNamespace(model="gemini-nano-banana-2.1",base_url="https://api.cometapi.com"))
        with patch.dict(os.environ,{"COMET_IMAGE_EDIT_PATH":"/v1beta/models/{model}:generateContent"}):
            self.assertEqual(effective_price(nano,"selfie",{},15),45)


    def test_marketplace_package_candidates(self):
        from app.providers.marketplace import MarketplaceProvider
        p=SimpleNamespace(model="gpt-image-2.6-sunburst",_shot_plan=MarketplaceProvider._shot_plan)
        for site in ("wildberries","amazon"):
            for output,roles,expected in (("photos",["angle","detail"],115),
                ("infographics",[],45),("complete",["angle","detail","lifestyle"],150)):
                payload={"marketplace":site,"output":output,"shot_roles":roles}
                self.assertEqual(price_for(p,"marketplace",payload),expected)
                self.assertFalse(strict_scope("marketplace",payload))
