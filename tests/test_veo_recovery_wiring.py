import unittest
from pathlib import Path


class VeoRecoveryWiringTests(unittest.TestCase):
    def test_veo_recovery_is_part_of_main(self):
        patched = (Path(__file__).resolve().parents[1] / "main.py").read_text(encoding="utf-8")
        self.assertIn("veoresume:", patched)
        self.assertIn("resume_only=resume_only", patched)
        self.assertIn("закончились предоплаченные кредиты Google AI Studio", patched)
        self.assertIn("https://ai.studio/projects", patched)
        self.assertIn("_on_veo_resume_callback", patched)


if __name__ == "__main__":
    unittest.main()
