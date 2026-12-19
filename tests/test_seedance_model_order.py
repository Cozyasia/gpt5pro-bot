import re
import unittest
from pathlib import Path

from video_studio import _model_candidates

ROOT = Path(__file__).resolve().parents[1]


class SeedanceModelOrderTest(unittest.TestCase):
    def _defaults(self):
        source = (ROOT / "main.py").read_text(encoding="utf-8")
        model = re.search(r'SEEDANCE_MODEL = os\.environ\.get\("SEEDANCE_MODEL", "([^"]+)"\)', source).group(1)
        fallbacks = re.search(r'os\.environ\.get\("SEEDANCE_MODEL_FALLBACKS", "([^"]*)"\)', source).group(1)
        return model, [x.strip() for x in fallbacks.split(",") if x.strip()]

    def test_routable_model_is_tried_first_and_dated_alias_kept_as_fallback(self):
        model, fallbacks = self._defaults()
        self.assertEqual(_model_candidates(model, fallbacks), ["seedance-2-5", "seedance-2-5-260628"])


if __name__ == "__main__":
    unittest.main()
