# -*- coding: utf-8 -*-
"""Paid launches ask for confirmation by default (owner rule: no silent charges)."""
from __future__ import annotations

import re
import unittest
from pathlib import Path

MAIN = (Path(__file__).resolve().parents[1] / "main.py").read_text(encoding="utf-8")


class PaidConfirmDefaultTests(unittest.TestCase):
    def test_confirmation_is_on_unless_explicitly_disabled(self):
        self.assertRegex(MAIN, r'NEYRONIX_PAID_CONFIRM_ENABLED = os\.environ\.get\("NEYRONIX_PAID_CONFIRM_ENABLED", "1"\)')

    def test_quote_message_has_a_real_line_break(self):
        line = next(l for l in MAIN.splitlines() if "После выполнения: {float(summary" in l)
        self.assertIn('кр.\\n"', line)
        self.assertNotIn('кр.\\\\n"', line)

    def test_confirm_buttons_and_handler_exist(self):
        self.assertIn('InlineKeyboardButton("✅ Подтвердить", callback_data=f"nq:yes:{quote.token}")', MAIN)
        self.assertIn("Баланс: {float(summary['balance_credits']):g} кр.", MAIN)
        self.assertIn('callback_data=f"nq:no:{quote.token}"', MAIN)
        self.assertRegex(MAIN, r'CallbackQueryHandler\(_neyronix_paid_quote_dispatch, pattern=r"\^nq:')
        self.assertIn("await _neyronix_paid_quote_callback(update, context)", MAIN)


if __name__ == "__main__":
    unittest.main()
