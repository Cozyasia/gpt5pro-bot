"""Deterministic post-processing for marketplace deliverables."""
from __future__ import annotations

import io
import re

from PIL import Image, ImageDraw, ImageFont, ImageStat


_FONT_PATHS = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
)
_BOLD_FONT_PATHS = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf",
)

# The product supplies the main accent. The marketplace colour appears only
# as a quiet outline, so it never competes with the product or the text.
_PRODUCT_ACCENTS = (
    (("малахит", "изумруд", "зелён", "зелен", "хаки"), (26, 105, 72, 255)),
    (("бирюз", "голуб", "син"), (36, 104, 158, 255)),
    (("розов", "малинов", "фукси"), (184, 55, 119, 255)),
    (("бордов", "красн", "алый"), (168, 48, 54, 255)),
    (("оранж", "терракот"), (183, 91, 37, 255)),
    (("фиолет", "сирен"), (111, 69, 158, 255)),
    (("золот",), (155, 112, 31, 255)),
    (("серебр", "серый"), (91, 105, 116, 255)),
    (("беж", "кремов"), (139, 112, 75, 255)),
    (("чёрн", "черн"), (48, 53, 58, 255)),
    (("бел",), (90, 112, 122, 255)),
)
_MARKETPLACE_ACCENTS = {
    "wildberries": (207, 54, 126, 255),
    "ozon": (115, 59, 198, 255),
    "yandex": (224, 172, 20, 255),
    "amazon": (49, 68, 87, 255),
}


def _font(size: int, *, bold: bool = False):
    paths = _BOLD_FONT_PATHS if bold else _FONT_PATHS
    for path in paths:
        try:
            return ImageFont.truetype(path, size=size)
        except OSError:
            continue
    return ImageFont.load_default()


def _clean(value: str) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip(" \t\r\n.,;:•·")


def _normalize_fact(value: str) -> str:
    text = _clean(value)
    if not text:
        return ""
    text = re.sub(r"^объем\b", "Объём", text, flags=re.IGNORECASE)
    text = re.sub(r"^объём\b", "Объём", text, flags=re.IGNORECASE)
    material = re.match(r"^материал\s*[:\-]?\s*(.+)$", text, flags=re.IGNORECASE)
    if material:
        text = material.group(1).strip()
    color = re.match(r"^цвет\s*[:\-]?\s*(.+)$", text, flags=re.IGNORECASE)
    if color:
        text = "Цвет: " + color.group(1).strip()
    if text:
        text = text[0].upper() + text[1:]
    return text.rstrip(" .,:;")


def _split_facts(value: str) -> list[str]:
    parts = re.split(r"[,;\n]+|\s+[·•]\s+", str(value or ""))
    return [fact for part in parts if (fact := _normalize_fact(part))]


def _brief_content(brief: str) -> tuple[str, list[str], str]:
    """Return title, seller-confirmed facts and a product-colour hint."""
    recognized = {}
    labels = {
        "Товар",
        "Точные характеристики",
        "Дополнительные сведения",
    }
    for raw_line in str(brief or "").splitlines():
        label, separator, value = raw_line.partition(":")
        if separator and label.strip() in labels:
            recognized[label.strip()] = value.strip()

    if recognized:
        title = _clean(recognized.get("Товар", ""))
        facts = []
        for label in ("Точные характеристики", "Дополнительные сведения"):
            facts.extend(_split_facts(recognized.get(label, "")))
        palette_hint = " ".join(
            [title, recognized.get("Точные характеристики", ""), recognized.get("Дополнительные сведения", "")]
        )
    else:
        entries = [_clean(line) for line in str(brief or "").splitlines() if _clean(line)]
        title = entries[0] if entries else ""
        facts = []
        for entry in entries[1:]:
            facts.extend(_split_facts(entry))
        palette_hint = " ".join(entries)

    unique = []
    seen = set()
    for fact in facts:
        key = fact.casefold()
        if key not in seen:
            seen.add(key)
            unique.append(fact)
    if not title and unique:
        title, unique = unique[0], unique[1:]
    if not title and not unique:
        raise ValueError("Для инфографики нужен подтверждённый текст.")
    return title, unique, palette_hint or title


def _product_accent(text: str) -> tuple[int, int, int, int]:
    normalized = str(text or "").casefold()
    for words, color in _PRODUCT_ACCENTS:
        if any(word in normalized for word in words):
            return color
    return (35, 112, 91, 255)


def _marketplace_accent(marketplace: str | None, product_accent):
    key = str(marketplace or "").casefold().replace(" ", "").replace("-", "")
    aliases = {
        "wildberries": "wildberries",
        "wb": "wildberries",
        "ozon": "ozon",
        "yandex": "yandex",
        "яндекс": "yandex",
        "amazon": "amazon",
    }
    return _MARKETPLACE_ACCENTS.get(aliases.get(key), product_accent)


def _relative_luminance(rgb) -> float:
    def channel(value):
        value = value / 255.0
        return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4

    red, green, blue = (channel(value) for value in rgb)
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def _contrast_ratio(first, second) -> float:
    high, low = sorted((_relative_luminance(first), _relative_luminance(second)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def _background_summary(source: Image.Image, box) -> tuple[tuple[int, int, int], float]:
    sample = source.convert("RGB").crop(box).resize((20, 20), Image.Resampling.BILINEAR)
    stats = ImageStat.Stat(sample)
    mean = tuple(int(value) for value in stats.mean[:3])
    variation = sum(stats.stddev[:3]) / 3
    return mean, variation


def _wrap_to_width(text: str, font, max_width: int) -> list[str]:
    """Wrap only between words, preserving each fact as one semantic bullet."""
    words = str(text or "").split()
    if not words:
        return []
    lines = []
    current = words[0]
    for word in words[1:]:
        candidate = current + " " + word
        if font.getlength(candidate) <= max_width:
            current = candidate
        else:
            lines.append(current)
            current = word
    lines.append(current)
    return lines


def build_infographic(
    source_png: bytes,
    confirmed_brief: str,
    *,
    marketplace: str | None = None,
) -> bytes:
    """Overlay exact seller-confirmed Russian facts with measured word wrapping."""
    try:
        source = Image.open(io.BytesIO(source_png)).convert("RGBA")
    except Exception as exc:
        raise ValueError("Не удалось подготовить основу инфографики.") from exc

    source = source.resize((1024, 1024), Image.Resampling.LANCZOS)
    title, facts, palette_hint = _brief_content(confirmed_brief)
    product_accent = _product_accent(palette_hint)
    platform_accent = _marketplace_accent(marketplace, product_accent)

    overlay = Image.new("RGBA", source.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    # Use direct text on calm backgrounds and a compact card when contrast needs help.
    panel = (674, 66, 997, 958)
    left = panel[0] + 34
    right = panel[2] - 27
    text_width = right - left
    mean_rgb, background_variation = _background_summary(
        source, (panel[0] + 20, panel[1] + 20, panel[2] - 15, panel[3] - 20)
    )
    mean_luminance = _relative_luminance(mean_rgb)
    product_contrast = _contrast_ratio(product_accent[:3], mean_rgb)
    safe_ink = (24, 34, 39) if mean_luminance >= 0.5 else (248, 249, 246)
    ink_color = product_accent[:3] if product_contrast >= 4.5 else safe_ink
    use_panel = background_variation > 38 or _contrast_ratio(ink_color, mean_rgb) < 4.5

    if use_panel:
        light_panel = mean_luminance >= 0.5
        draw.rounded_rectangle(
            (panel[0] + 7, panel[1] + 9, panel[2] + 7, panel[3] + 9),
            radius=28,
            fill=(18, 30, 35, 24),
        )
        draw.rounded_rectangle(
            panel,
            radius=28,
            fill=(255, 254, 250, 235) if light_panel else (15, 25, 33, 215),
            outline=(*platform_accent[:3], 118),
            width=2,
        )
        draw.rounded_rectangle(
            (panel[0] + 2, panel[1] + 20, panel[0] + 8, panel[3] - 20),
            radius=4,
            fill=product_accent,
        )
        ink_color = (25, 34, 39) if light_panel else (248, 249, 246)
    else:
        draw.rounded_rectangle(
            (left, panel[1] + 2, right, panel[1] + 5),
            radius=2,
            fill=(*platform_accent[:3], 205),
        )

    bullet_color = product_accent[:3] if product_contrast >= 3 else ink_color
    kicker = _font(15, bold=True)
    draw.text((left, 100), "КАРТОЧКА ТОВАРА", font=kicker, fill=(*ink_color, 255))

    title_font = _font(27, bold=True)
    title_lines = _wrap_to_width(title, title_font, text_width)
    while len(title_lines) > 3 and title_font.size > 20:
        title_font = _font(title_font.size - 2, bold=True)
        title_lines = _wrap_to_width(title, title_font, text_width)

    y = 139
    title_line_height = title_font.size + 10
    for line in title_lines:
        draw.text((left, y), line, font=title_font, fill=(*ink_color, 255))
        y += title_line_height

    divider_y = y + 11
    draw.rounded_rectangle(
        (left, divider_y, min(right, left + 92), divider_y + 5),
        radius=2,
        fill=product_accent,
    )
    section_y = divider_y + 31
    section_font = _font(15, bold=True)
    draw.text((left, section_y), "ФАКТЫ О ТОВАРЕ", font=section_font, fill=(*ink_color, 220))

    if facts:
        facts_start = section_y + 43
        bottom = panel[3] - 35
        body_size = 21
        while body_size > 15:
            body_font = _font(body_size)
            wrapped = [_wrap_to_width(fact, body_font, text_width - 27) for fact in facts]
            line_height = body_size + 8
            required_height = sum(max(1, len(lines)) * line_height for lines in wrapped) + max(0, len(facts) - 1) * 12
            if required_height <= bottom - facts_start:
                break
            body_size -= 1
        body_font = _font(body_size)
        wrapped = [_wrap_to_width(fact, body_font, text_width - 27) for fact in facts]
        line_height = body_size + 8
        used_height = sum(max(1, len(lines)) * line_height for lines in wrapped)
        available_gap = (bottom - facts_start - used_height) / max(1, len(facts) - 1)
        row_gap = min(36, max(12, int(available_gap)))

        y = facts_start
        bullet_x = left + 1
        text_x = left + 25
        for lines in wrapped:
            draw.ellipse(
                (bullet_x, y + max(5, body_size // 3), bullet_x + 9, y + max(14, body_size // 3 + 9)),
                fill=bullet_color,
            )
            for line_index, line in enumerate(lines):
                draw.text((text_x, y + line_index * line_height), line, font=body_font, fill=(*ink_color, 255))
            y += max(1, len(lines)) * line_height + row_gap

    result = Image.alpha_composite(source, overlay).convert("RGB")
    output = io.BytesIO()
    result.save(output, format="PNG", optimize=True)
    return output.getvalue()
