import io
import unittest

from PIL import Image

from neyrobot_prod.marketplace_assets import (
    build_infographic, format_marketplace_image, _brief_lines,
)


class MarketplaceAssetTests(unittest.TestCase):
    def test_infographic_text_excludes_visual_direction(self):
        lines = _brief_lines(
            "Товар: Миниатюра духов\n"
            "Точные характеристики: Стеклянный флакон 10 мл\n"
            "Дополнительные сведения: Компактный формат\n"
            "Визуальный стиль и ограничения: Премиальный тёмный фон"
        )
        text = " ".join(lines)
        self.assertIn("10 мл", text)
        self.assertNotIn("тёмный фон", text)

    def test_infographic_is_rendered_locally_from_confirmed_russian_brief(self):
        source = io.BytesIO()
        Image.new("RGB", (1024, 1024), "white").save(source, format="PNG")
        result = build_infographic(
            source.getvalue(),
            "Фарфоровая чашка\nОбъём 300 мл\nМожно мыть в посудомоечной машине",
        )
        rendered = Image.open(io.BytesIO(result))
        self.assertEqual(rendered.size, (1200, 1600))
        self.assertNotEqual(result, source.getvalue())

    def test_platform_canvas_sizes_follow_selected_marketplace(self):
        source = io.BytesIO()
        Image.new("RGB", (900, 1200), "white").save(source, format="PNG")
        self.assertEqual(
            Image.open(io.BytesIO(format_marketplace_image(source.getvalue(), "wildberries"))).size,
            (1200, 1600),
        )
        self.assertEqual(
            Image.open(io.BytesIO(format_marketplace_image(source.getvalue(), "amazon"))).size,
            (1200, 1200),
        )


if __name__ == "__main__":
    unittest.main()
