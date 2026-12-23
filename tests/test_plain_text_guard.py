# -*- coding: utf-8 -*-
from __future__ import annotations

import asyncio
import unittest
from pathlib import Path

from neyrobot_prod import plain_text_guard as g

MEDICAL = ("Часто он бывает временным из-за **обезвоживания**, жары.\n"
           "- у женщин — выше **150–160 г/л**;\n"
           "и смотреть **гематокрит, эритроциты,\nнасыщение кислородом**.\n"
           "## Что делать\nИсточник: https://example.com/a__b**c")


class Recorder:
    def __init__(self):
        self.calls = []

    async def send_message(self, chat_id, text, parse_mode=None, entities=None, **kw):
        self.calls.append((text, parse_mode))

    async def edit_message_text(self, text, chat_id=None, message_id=None, inline_message_id=None, parse_mode=None, **kw):
        self.calls.append((text, parse_mode))


class PlainTextGuardTests(unittest.TestCase):
    def test_clean_real_medical_answer(self):
        out = g.clean(MEDICAL)
        self.assertNotIn("**", out.replace("https://example.com/a__b**c", ""))
        self.assertIn("из-за обезвоживания, жары", out)
        self.assertIn("выше 150–160 г/л;", out)
        self.assertIn("гематокрит, эритроциты,\nнасыщение кислородом.", out)
        self.assertIn("\nЧто делать\n", out)
        self.assertIn("https://example.com/a__b**c", out)
        self.assertIn("- у женщин", out)  # list markers are left alone

    def test_untouched_cases(self):
        for text in ("2**3 = 8 и snake_case_name", "```python\nx = 2**3\n```", "Тег #новости в тексте", "", None, 42):
            self.assertEqual(g.clean(text), text)

    def test_wrapper_cleans_only_messages_without_markup(self):
        rec = Recorder()
        send = g._wrap(Recorder.send_message, 1, 2)
        edit = g._wrap(Recorder.edit_message_text, 0, 4)

        async def go():
            await send(rec, 1, "**жирно**")
            await send(rec, 1, text="**жирно**")
            await send(rec, 1, "**жирно**", parse_mode="Markdown")
            await send(rec, 1, "**жирно**", entities=[object()])
            await send(rec, 1, "**жирно**", "HTML")
            await edit(rec, "**жирно**", chat_id=1, message_id=2)
            await edit(rec, "<b>x</b> **y**", chat_id=1, message_id=2, parse_mode="HTML")

        asyncio.run(go())
        self.assertEqual([c[0] for c in rec.calls], [
            "жирно", "жирно", "**жирно**", "**жирно**", "**жирно**", "жирно", "<b>x</b> **y**"])

    def test_install_is_idempotent_on_extbot(self):
        from telegram.ext import ExtBot
        g.install()
        first = ExtBot.send_message
        g.install()
        self.assertIs(ExtBot.send_message, first)
        self.assertTrue(getattr(ExtBot.send_message, g._FLAG, False))
        self.assertTrue(getattr(ExtBot.edit_message_text, g._FLAG, False))

    def test_main_installs_the_guard(self):
        main = (Path(__file__).resolve().parents[1] / "main.py").read_text(encoding="utf-8")
        self.assertIn("_plain_text_guard.install()", main)
        self.assertLess(main.index("_plain_text_guard.install()"), main.index("def build_application("))


if __name__ == "__main__":
    unittest.main()
