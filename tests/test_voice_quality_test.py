import unittest
from neyrobot_prod.voice_quality_test import build_samples, SAMPLE

class VoiceQualityTests(unittest.TestCase):
    def test_comparison(self):
        baseline, male, female = build_samples("tts-1", "alloy")
        self.assertEqual(baseline.payload["model"], "tts-1")
        self.assertEqual(baseline.payload["voice"], "alloy")
        self.assertNotIn("instructions", baseline.payload)
        for sample in (male, female):
            self.assertEqual(sample.payload["model"], "gpt-4o-mini-tts")
            self.assertIn("русском", sample.payload["instructions"])
        self.assertNotEqual(male.payload["voice"], female.payload["voice"])
        for sample in (baseline, male, female):
            self.assertEqual(sample.payload["input"], SAMPLE)
            self.assertEqual(sample.payload["response_format"], "mp3")
    def test_missing_baseline(self):
        with self.assertRaises(ValueError):
            build_samples("", "alloy")
    def test_independent_payloads(self):
        first = build_samples("tts-1", "alloy")
        first[0].payload["input"] = "changed"
        self.assertEqual(build_samples("tts-1", "alloy")[0].payload["input"], SAMPLE)
