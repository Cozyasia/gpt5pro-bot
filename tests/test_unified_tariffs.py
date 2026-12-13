import json
import os
import unittest
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from app.providers.comet import CometVideoProvider
from app.services.unified_tariffs import (Stage, TariffUnavailable, effective_price,
    load_rates, quote, stage_plan, price_for, video_stage)

class UnifiedTariffsTests(unittest.TestCase):
    def setUp(self):
        self.video = CometVideoProvider(SimpleNamespace(available=True), ("seedance-2-5",))
        self.rates = {
            "video:seedance-2-5:1280x720:t2v:second": "0.2079",
            "video:seedance-2-5:720x1280:i2v:second": "0.2079",
            "video:seedance-2-5:1280x720:i2v:second": "0.2079",
            "local:video-continue:assembly:job": "0.03",
            "local:marketplace-video:assembly:job": "0.03",
            "tts:yandex:speechkit:marketplace-1200chars:job": "0.02",
            "local:music-clip:assembly:job": "0.03",
            "music:comet-suno:chirp-bluejay:job": "0.20",
        }
        self.settle = patch("neyronix_pricing.settlement_inputs",
            return_value=(Decimal("6290")/Decimal("7000"), Decimal("100")))
        self.settle.start()
        self.addCleanup(self.settle.stop)

    def test_seedance_matches_existing_telegram_reference(self):
        actual = [price_for(self.video, "video", {"model_id":"comet:seedance-2-5",
                    "seconds": n}, rates=self.rates) for n in (4,8,15)]
        self.assertEqual(actual, [245,490,915])

    def test_missing_and_invalid_stage_never_underquoted(self):
        for bad in (0,-1,True,"NaN","Infinity",None):
            with self.assertRaises(TariffUnavailable):
                quote([Stage("a")], {"a":bad})
        with self.assertRaises(TariffUnavailable):
            quote([Stage("a"), Stage("b")], {"a":"0.2"})
        for seconds in (3,31,True,4.5,"8"):
            with self.assertRaises(TariffUnavailable):
                video_stage("seedance-2-5","1280x720",seconds,reference=False)
        with self.assertRaises(TariffUnavailable):
            load_rates('{"a":1,"a":2}')

    def test_strict_scope_preserves_unlimited_and_blocks_unverified_size(self):
        p={"model_id":"comet:seedance-2-5","seconds":8}
        with patch.dict(os.environ, {"WEB_TARIFF_MODE":"strict",
            "WEB_TARIFF_STRICT_KINDS":"video,audio",
            "WEB_VERIFIED_STAGE_COSTS_USD":json.dumps(self.rates)}, clear=False):
            self.assertEqual(effective_price(self.video,"video",p,45),490)
            self.assertEqual(effective_price(self.video,"video",p,45,unlimited=True),0)
            with self.assertRaises(TariffUnavailable):
                effective_price(self.video,"video",{**p,"size":"720x720"},45)
            self.assertEqual(effective_price(None,"text",{},1),1)
        with patch.dict(os.environ, {"WEB_TARIFF_MODE":"audit","WEB_VERIFIED_STAGE_COSTS_USD":"{}"}):
            self.assertEqual(effective_price(self.video,"video",p,45),45)

    def test_composite_video_continuation_and_marketplace(self):
        stages, composite=stage_plan(None,"video_continue",{},media_size="1280x720")
        self.assertTrue(composite)
        self.assertEqual(stages[0].units,8)
        self.assertGreater(quote(stages,self.rates,composite=True),490)
        with patch("app.providers.marketplace._voiceover_config",return_value={"provider":"yandex"}):
            stages, composite=stage_plan(SimpleNamespace(video_model="seedance-2-5"),
                "marketplace",{"output":"video"})
            self.assertTrue(composite)
            self.assertEqual(stages[0].units,15)
            self.assertGreater(quote(stages,self.rates,composite=True),915)

    def test_music_clip_and_lipsync_account_for_every_stage(self):
        stages, composite=stage_plan(None,"music_clip",{"aspect":"16:9"})
        self.assertTrue(composite)
        self.assertEqual([s.units for s in stages],[8,8,1])
        self.assertGreater(quote(stages,self.rates,composite=True),980)
        stages, composite=stage_plan(SimpleNamespace(direct=False,lip_sync=True,text_model="verified-test"),
            "video_translate_lipsync",{})
        self.assertTrue(composite)
        self.assertEqual(len(stages),6)
        with self.assertRaises(TariffUnavailable):
            quote(stages,self.rates,composite=True)

    def test_music_price_uses_actual_model(self):
        provider=SimpleNamespace(client=SimpleNamespace(model="chirp-bluejay"),
            capabilities=lambda:SimpleNamespace(provider_name="comet-suno"))
        self.assertEqual(price_for(provider,"audio",{},rates=self.rates),60)
        provider.client.model="other"
        with self.assertRaises(TariffUnavailable):
            price_for(provider,"audio",{},rates=self.rates)
