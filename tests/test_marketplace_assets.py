import io
import unittest

from PIL import Image

from neyrobot_prod.marketplace_assets import (
    build_infographic, _split_facts, brief_fact_conflicts,
)


class MarketplaceAssetTests(unittest.TestCase):
    def test_infographic_is_rendered_locally_from_confirmed_russian_brief(self):
        source = io.BytesIO()
        Image.new("RGB", (1024, 1024), "white").save(source, format="PNG")
        result = build_infographic(
            source.getvalue(),
            "Фарфоровая чашка\nОбъём 300 мл\nМожно мыть в посудомоечной машине",
            marketplace="wildberries",
        )
        rendered = Image.open(io.BytesIO(result))
        self.assertEqual(rendered.size, (1200, 1600))
        self.assertNotEqual(result, source.getvalue())


    def test_decimal_comma_stays_inside_the_measurement(self):
        facts = _split_facts("Объём 1,5 л, материал фарфор")
        self.assertEqual(len(facts), 2)
        self.assertIn("1,5 л", facts[0])
        self.assertIn("фарфор", facts[1].casefold())

    def test_conflict_check_rejects_number_only_substring_matches(self):
        brief = (
            "Товар: Флакон\n"
            "Точные характеристики:\n"
            "Объём: 50 мл\n"
            "Факты для инфографики:\n"
            "Объём: 150 мл"
        )
        conflicts = brief_fact_conflicts(brief)
        self.assertEqual(len(conflicts), 1)
        self.assertIn("150 мл", conflicts[0])

    def test_conflict_check_accepts_same_value_with_compact_units(self):
        brief = (
            "Товар: Флакон\n"
            "Точные характеристики:\n"
            "Объём: 1,5 л\n"
            "Факты для инфографики:\n"
            "Объём: 1.5л"
        )
        self.assertEqual(brief_fact_conflicts(brief), [])

if __name__ == "__main__":
    unittest.main()
