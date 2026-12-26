# -*- coding: utf-8 -*-
from __future__ import annotations

import re
import unittest
from pathlib import Path

from neyrobot_prod import doc_summary as ds

SAMPLE = """- **«Воскресенье»** — коттеджный посёлок.
## Инфраструктура
  - школа на **950 мест**;
  * детсады __700 мест__
Код: `x`"""


class DocSummaryTests(unittest.TestCase):
    def test_markdown_is_removed_for_plain_telegram(self):
        out = ds.to_plain(SAMPLE)
        for mark in ("**", "__", "##", "`"):
            self.assertNotIn(mark, out)
        self.assertIn("• «Воскресенье» — коттеджный посёлок.", out)
        self.assertIn("Инфраструктура", out)
        self.assertIn("  • школа на 950 мест;", out)
        self.assertIn("• детсады 700 мест", out)

    def test_urls_are_kept_intact(self):
        text = "**Источники:**\n- https://example.com/a_b__c__d*e*f\n- [Яндекс](https://yandex.ru/pogoda/moscow)"
        out = ds.to_plain(text)
        self.assertIn("https://example.com/a_b__c__d*e*f", out)
        self.assertIn("Источники:", out)
        self.assertNotIn("**", out.replace("https://example.com/a_b__c__d*e*f", ""))

    def test_math_and_plain_stars_survive(self):
        self.assertEqual(ds.to_plain("площадь 10 * 50 м"), "площадь 10 * 50 м")

    def test_split_respects_limit_and_keeps_text(self):
        text = "\n".join(f"строка {i} " + "x" * 90 for i in range(200))
        parts = ds.split_parts(text, limit=1000)
        self.assertTrue(all(len(p) <= 1000 for p in parts))
        self.assertEqual("\n".join(parts).replace("\n", ""), text.replace("\n", ""))
        self.assertEqual(ds.split_parts("a" * 2500, limit=1000), ["a" * 1000, "a" * 1000, "a" * 500])
        self.assertEqual(ds.split_parts("   "), [])

    def test_final_prompt_has_the_structure_and_no_markdown_rule(self):
        p = ds.final_prompt("текст", "коротко", "PDF, «a.pdf», 13 стр.", from_parts=False)
        for section in ("📄 Документ", "💡 Суть", "🔢 Ключевые цифры", "🗂 Содержание", "❓ Чего в документе нет", "✅ Вопросы"):
            self.assertIn(section, p)
        self.assertIn("без Markdown", p)
        self.assertIn("коротко", p)
        self.assertIn("13 стр.", p)
        self.assertIn("ничего не придумывай", p)
        self.assertIn("не больше 5 пунктов", p)
        self.assertIn("сгруппируй", p)
        self.assertIn("не повторяй его в разных разделах", p)
        self.assertIn("объедини его и укажи оба названия", p)

    def test_file_meta(self):
        self.assertEqual(ds.file_meta("a.docx", "DOCX"), "DOCX, «a.docx»")
        self.assertEqual(ds.file_meta("", "TXT"), "TXT")
        self.assertEqual(ds.file_meta("bad.pdf", "PDF", b"not a pdf"), "PDF, «bad.pdf»")

    def test_main_uses_the_module_and_splits_long_answers(self):
        main = (Path(__file__).resolve().parents[1] / "main.py").read_text(encoding="utf-8")
        self.assertEqual(main.count("for _part in _ds.split_parts(summary):"), 2)
        body = re.search(r"^async def summarize_long_text\(.*?(?=^(?:async )?def |^# =)", main, re.S | re.M).group(0)
        self.assertIn("_ds.final_prompt(", body)
        self.assertEqual(body.count("_ds.to_plain("), 2)


if __name__ == "__main__":
    unittest.main()
