# -*- coding: utf-8 -*-
"""The legacy fun menu's own back button leads to the main menu, not to itself."""
from __future__ import annotations

import re
import unittest
from pathlib import Path

MAIN = (Path(__file__).resolve().parents[1] / "main.py").read_text(encoding="utf-8")


class FunMenuBackButtonTests(unittest.TestCase):
    def test_legacy_fun_menu_back_goes_to_root(self):
        m = re.search(r"^def _legacy_fun_quick_kb\(.*?^    return InlineKeyboardMarkup\(rows\)", MAIN, re.S | re.M)
        self.assertIsNotNone(m)
        body = m.group(0)
        self.assertIn('callback_data="mode:root"', body)
        self.assertNotIn('callback_data="fun:back"', body)

    def test_submenus_still_return_to_the_fun_menu(self):
        self.assertIn('"mode:fun" if prefix == "act" else "fun:back"', MAIN)


if __name__ == "__main__":
    unittest.main()
