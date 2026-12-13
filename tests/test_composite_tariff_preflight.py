import json
import os
import unittest
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from app.providers.video_continue import canvas_size
from app.providers.music_clip import SIZES
from app.services.composite_tariff_audit import report
from app.services.unified_tariffs import effective_price, TariffUnavailable, stage_plan

class CompositePreflightTests(unittest.TestCase):
    def setUp(self):
        self.provider = SimpleNamespace(available=True, video_model="seedance-2-5")
        rates = {"local:video-continue:assembly:job":"0.10",
                 "local:marketplace-video:assembly:job":"0.10",
                 "local:music-clip:assembly:job":"0.10"}
        for size in ("1280x720","720x1280","960x960"):
            for kind in ("t2v","i2v"):
                rates[f"video:seedance-2-5:{size}:{kind}:second"]="0.2079"
        self.env = patch.dict(os.environ, {"WEB_TARIFF_MODE":"strict",
            "WEB_TARIFF_STRICT_KINDS":"video,audio,video_continue,marketplace:video",
            "WEB_VERIFIED_STAGE_COSTS_USD":json.dumps(rates)})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.settle = patch("neyronix_pricing.settlement_inputs",
            return_value=(Decimal("6290")/Decimal("7000"),Decimal("100")))
        self.settle.start()
        self.addCleanup(self.settle.stop)

    def test_exact_documented_square_size(self):
        self.assertEqual(canvas_size({"width":1080,"height":1080}),(960,960))
        self.assertEqual(canvas_size({"width":720,"height":1280}),(720,1280))
        self.assertEqual(SIZES["1:1"],(960,960))

    def test_continuation_candidate_and_strict_price_match(self):
        rows = {r["scenario"]:r for r in report({"video_continue":self.provider})["scenarios"]}
        for name,size in (("continue_landscape","1280x720"),("continue_portrait","720x1280"),("continue_square","960x960")):
            row=rows[name]
            self.assertTrue(row["strict"])
            self.assertEqual(row["missing_stage_count"],0)
            self.assertEqual(row["candidate_credits"],520)
            self.assertEqual(effective_price(self.provider,"video_continue",{},45,media_size=size),520)
        self.assertEqual(effective_price(self.provider,"video_continue",{},45,unlimited=True),0)

    def test_marketplace_no_unverified_voice_tariff(self):
        with patch("app.providers.marketplace._voiceover_config",return_value={
                "provider":"openai","model":"gpt-4o-mini-tts","base_url":"https://api.openai.com/v1"}):
            rows={r["scenario"]:r for r in report({"marketplace":self.provider})["scenarios"]}
            self.assertEqual(rows["marketplace_video"]["missing_stage_count"],1)
            self.assertIsNone(rows["marketplace_video"]["candidate_credits"])
            with self.assertRaises(TariffUnavailable):
                effective_price(self.provider,"marketplace",{"output":"video"},45)
            self.assertEqual(effective_price(self.provider,"marketplace",{"output":"video"},45,unlimited=True),0)

    def test_custom_tts_endpoint_does_not_inherit_public_rate(self):
        with patch("app.providers.marketplace._voiceover_config",return_value={
            "provider":"openai","model":"gpt-4o-mini-tts","base_url":"https://example.com/v1"}):
            with self.assertRaises(TariffUnavailable):
                stage_plan(self.provider,"marketplace",{"output":"video"})
