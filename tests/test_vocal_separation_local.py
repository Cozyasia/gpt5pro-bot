import os
import unittest
from pathlib import Path

import numpy as np

from neyrobot_prod import vocal_separation_local as vsl

ROOT = Path(__file__).resolve().parents[1]


def _tone_mix(seconds=7.0):
    t = np.arange(int(seconds * vsl.SAMPLE_RATE)) / vsl.SAMPLE_RATE
    left = 0.3 * np.sin(2 * np.pi * 220 * t) + 0.2 * np.sin(2 * np.pi * 3300 * t)
    right = 0.3 * np.sin(2 * np.pi * 330 * t)
    return np.stack([left, right]).astype(np.float32)


class TransformTest(unittest.TestCase):
    def test_identity_model_reconstructs_audio(self):
        for name, prof in vsl.PROFILES.items():
            mix = _tone_mix()
            out = vsl.separate_array(mix, run_model=lambda b: b, model_profile=prof) / prof["compensate"]
            self.assertEqual(out.shape, mix.shape, name)
            err = np.sqrt(np.mean((out - mix) ** 2)) / np.sqrt(np.mean(mix ** 2))
            self.assertLess(err, 1e-3, name)

    def test_model_sees_documented_shape(self):
        seen = []

        def fake(batch):
            seen.append(batch.shape)
            return np.zeros_like(batch)

        prof = vsl.PROFILES[vsl.DEFAULT_MODEL]
        out = vsl.separate_array(_tone_mix(12.0), run_model=fake, model_profile=prof)
        self.assertTrue(all(s == (1, 4, prof["dim_f"], vsl.DIM_T) for s in seen))
        self.assertGreaterEqual(len(seen), 2)
        self.assertFalse(np.any(out))

    def test_rejects_mono(self):
        with self.assertRaises(ValueError):
            vsl.separate_array(np.zeros((1, 1000), np.float32), run_model=lambda b: b)

    def test_default_is_the_light_model(self):
        self.assertEqual(vsl.DEFAULT_MODEL, "UVR_MDXNET_1_9703.onnx")
        self.assertEqual(vsl.profile("/x/unknown.onnx"), vsl.PROFILES[vsl.DEFAULT_MODEL])


class WiringTest(unittest.TestCase):
    def test_dockerfile_pins_model_checksum(self):
        docker = (ROOT / "Dockerfile").read_text(encoding="utf-8")
        self.assertIn("UVR_MDXNET_1_9703.onnx", docker)
        self.assertIn("229ad3bb96a037e89d8ed86732d6d3675856e6a07c3e3f02896eac01ec7ee4be", docker)
        self.assertIn("onnxruntime==", (ROOT / "requirements.txt").read_text(encoding="utf-8"))

    def test_main_uses_local_child_process_not_suno(self):
        source = (ROOT / "main.py").read_text(encoding="utf-8")
        body = source[source.index("async def _resolve_vocal_driver_audio("):source.index("async def _run_vocal_scene_kling_avatar(")]
        self.assertIn("neyrobot_prod.vocal_separation_local", body)
        self.assertIn("_VOCAL_SEPARATION_LOCK", body)
        self.assertNotIn("/suno/", body)
        self.assertNotIn("SUNO_BASE_URL", body)


@unittest.skipUnless(os.path.isfile(vsl.model_path()), "separation model not present")
class RealModelTest(unittest.TestCase):
    def test_separates_tones_without_crashing(self):
        out = vsl.separate_array(_tone_mix(7.0))
        self.assertEqual(out.shape, (2, int(7.0 * vsl.SAMPLE_RATE)))
        self.assertTrue(np.isfinite(out).all())


if __name__ == "__main__":
    unittest.main()
