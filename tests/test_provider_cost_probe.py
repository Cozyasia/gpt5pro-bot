import base64
import unittest
from unittest.mock import patch
from app.services.provider_cost_probe import speech_probe, SCRIPT
from app.services.realtime_speech import collect
from test_realtime_speech import Socket, events

class ProviderCostProbeTests(unittest.TestCase):
    def test_speech_metrics_are_numeric_only(self):
        e=events()
        e[-1]["response"]["usage"]={"input_tokens":11,"output_tokens":22,
            "output_token_details":{"audio_tokens":20,"text_tokens":2,"unexpected":"secret"},
            "unexpected":"secret"}
        metrics={}
        collect(Socket(e),"Привет мир","alloy",metrics=metrics)
        self.assertEqual(metrics["duration_seconds"],0.1)
        self.assertTrue(metrics["script_match"])
        self.assertEqual(metrics["output_token_details"],{"audio_tokens":20,"text_tokens":2})
        self.assertNotIn("secret",str(metrics))
    def test_long_speech_success(self):
        def fake(text,voice,**kw):
            self.assertEqual(text,SCRIPT)
            kw["metrics"].update(duration_seconds=15,script_match=True)
            return b"mp3"
        with patch("app.services.realtime_speech.realtime_speech",side_effect=fake):
            self.assertTrue(speech_probe()["success"])
    def test_short_output_rejected(self):
        def fake(text,voice,**kw):
            kw["metrics"].update(duration_seconds=2,script_match=True)
            return b"mp3"
        with patch("app.services.realtime_speech.realtime_speech",side_effect=fake):
            with self.assertRaises(ValueError):
                speech_probe()
