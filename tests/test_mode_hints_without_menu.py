# -*- coding: utf-8 -*-
"""Choosing a submenu item sends only the hint and waits for input; the submenu
is not sent again under the hint."""
from __future__ import annotations

import re
import unittest
from pathlib import Path

MAIN = (Path(__file__).resolve().parents[1] / "main.py").read_text(encoding="utf-8")
BODY = re.search(r"^async def on_mode_cb\(.*?(?=^(?:async )?def )", MAIN, re.S | re.M).group(0)

HINT_ACTIONS = (
    "act:free", "act:study:pdf_summary", "act:study:explain", "act:study:tasks", "act:study:essay",
    "act:study:exam_plan", "act:work:doc", "act:work:report", "act:work:plan", "act:work:idea",
    "act:open:runway", "act:open:mj", "act:open:voice",
)


def branch(action: str) -> str:
    start = BODY.index(f'if data == "{action}":')
    nxt = re.search(r"\n    (?:if |# ===|await q\.answer\(\)\n\n)", BODY[start + 10:])
    return BODY[start:start + 10 + (nxt.start() if nxt else len(BODY))]


class ModeHintsWithoutMenuTests(unittest.TestCase):
    def test_hint_branches_do_not_resend_a_menu(self):
        for action in HINT_ACTIONS:
            with self.subTest(action=action):
                text = branch(action)
                self.assertIn("reply_text(", text)
                self.assertNotRegex(text, r"reply_markup=(_mode_kb|modes_root_kb|medicine_kb)\(")

    def test_medical_hint_has_no_menu(self):
        start = BODY.index('if data.startswith("act:med:"):')
        text = BODY[start:BODY.index("# === Модули", start)]
        self.assertIn("_medical_menu_text(track)", text)
        self.assertNotIn("medicine_kb()", text)

    def test_menus_themselves_still_render(self):
        self.assertIn("await _send_mode_menu(update, context, key)", BODY)


if __name__ == "__main__":
    unittest.main()
