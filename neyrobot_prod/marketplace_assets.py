"""Deterministic post-processing for marketplace deliverables."""
from __future__ import annotations

import io
import re

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

from .marketplace_profiles import marketplace_profile


_FONT_PATHS = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
)
_BOLD_FONT_PATHS = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf",
)
_SERIF_FONT_PATHS = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
    "/usr/share/fonts/truetype/liberation2/LiberationSerif-Regular.ttf",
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


def _font(size: int, *, bold: bool = False):
    paths = _BOLD_FONT_PATHS if bold else _FONT_PATHS
    for path in paths:
        try:
            return ImageFont.truetype(path, size=size)
        except OSError:
            continue
    return ImageFont.load_default()


def _serif_font(size: int, *, bold: bool = False):
    paths = (
        ("/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",)
        if bold else _SERIF_FONT_PATHS
    )
    for path in paths:
        try:
            return ImageFont.truetype(path, size=size)
        except OSError:
            continue
    return _font(size, bold=bold)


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
    parts = re.split(
        r"[,;\n]+|\s+[·•]\s+|(?<=[.!?])\s+",
        str(value or ""),
    )
    return [fact for part in parts if (fact := _normalize_fact(part))]


def _brief_content(brief: str) -> tuple[str, list[str], str]:
    """Return a title, up to three print-safe facts, and product-colour hints."""
    sections = {
        "Точные характеристики": [],
        "Дополнительные сведения": [],
        "Факты для инфографики": [],
    }
    title = ""
    exact = []
    palette_values = []
    current_section = None
    section_labels = set(sections)
    non_fact_labels = {
        "визуальный стиль и ограничения", "фотографий", "фотографии", "количество фото",
        "правила макета", "площадка", "формат", "длительность", "сценарий",
    }
    exact_labels = {
        "материал", "цвет", "объём", "объем", "размер", "комплектация", "совместимость",
    }

    for raw_line in str(brief or "").splitlines():
        # Keep a trailing colon so a section heading such as
        # "Факты для инфографики:" is recognized as a field.
        line = re.sub(r"\s+", " ", raw_line).strip()
        if not line:
            continue
        label, separator, value = line.partition(":")
        label_key = label.strip().casefold()
        if separator and label.strip() == "Товар":
            title = _clean(value)
            current_section = None
        elif separator and label.strip() in section_labels:
            current_section = label.strip()
            sections[current_section].append(value.strip())
        elif separator and label_key in exact_labels:
            exact.extend(_split_facts(value))
            palette_values.append(value.strip())
            current_section = None
        elif separator and label_key in non_fact_labels:
            current_section = None
        elif current_section:
            sections[current_section].append(line)

    recognized = bool(title or any(sections.values()) or exact)
    if recognized:
        exact.extend(_split_facts("\n".join(sections["Точные характеристики"])))
        selected = _split_facts("\n".join(sections["Факты для инфографики"]))
        extras = _split_facts("\n".join(sections["Дополнительные сведения"]))
        palette_hint = " ".join((title, *palette_values, *sections["Точные характеристики"]))
        # Seller-selected facts lead. Exact confirmed specifications fill gaps
        # when a repeated volume is already displayed in its own badge.
        facts = [*selected, *extras, *exact]
        volume_match = re.search(
            r"(?<!\w)(\d+(?:[.,]\d+)?)\s*(мл|ml|л|l|г|кг)\b",
            " ".join((title, *exact)), flags=re.IGNORECASE,
        )
        if volume_match:
            amount, unit = volume_match.group(1).replace(",", "."), volume_match.group(2).casefold()
            facts = [
                fact for fact in facts
                if not re.search(
                    rf"(?<!\w){re.escape(amount).replace(r'\.', r'[.,]')}\s*{re.escape(unit)}\b",
                    fact, flags=re.IGNORECASE,
                )
            ]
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
        if key and key not in seen and key not in _clean(title).casefold():
            seen.add(key)
            unique.append(fact)
    if not title and unique:
        title, unique = unique[0], unique[1:]
    if not title and not unique:
        raise ValueError("Для инфографики нужен подтверждённый текст.")
    return title, unique[:3], palette_hint or title


def _brief_lines(brief: str) -> list[str]:
    """Return only seller-confirmed text, keeping older internal callers compatible."""
    title, facts, _ = _brief_content(brief)
    return [value for value in (title, *facts) if value]


def _product_accent(text: str) -> tuple[int, int, int, int]:
    normalized = str(text or "").casefold()
    for words, color in _PRODUCT_ACCENTS:
        if any(word in normalized for word in words):
            return color
    return (35, 112, 91, 255)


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


def format_marketplace_image(source_png: bytes, marketplace: str | None) -> bytes:
    """Create the target canvas without cropping or stretching the product."""
    try:
        with Image.open(io.BytesIO(source_png)) as original:
            source = ImageOps.exif_transpose(original).convert("RGB")
    except Exception as exc:
        raise ValueError("Не удалось прочитать изображение товара.") from exc

    profile = marketplace_profile(marketplace)
    target_size = profile.canvas_size
    if target_size is None:
        output = io.BytesIO()
        source.save(output, format="PNG", optimize=True)
        return output.getvalue()

    if source.size == target_size:
        canvas = source
    else:
        foreground = ImageOps.contain(source, target_size, method=Image.Resampling.LANCZOS)
        if foreground.size == target_size:
            canvas = foreground
        else:
            cover = ImageOps.fit(source, target_size, method=Image.Resampling.LANCZOS)
            blur_radius = max(18, min(target_size) // 28)
            canvas = cover.filter(ImageFilter.GaussianBlur(radius=blur_radius))
            neutral = Image.new("RGB", target_size, (248, 248, 246))
            canvas = Image.blend(canvas, neutral, 0.22)
            x = (target_size[0] - foreground.width) // 2
            y = (target_size[1] - foreground.height) // 2
            canvas.paste(foreground, (x, y))

    output = io.BytesIO()
    canvas.save(output, format="PNG", optimize=True)
    return output.getvalue()


def build_infographic(
    source_png: bytes,
    confirmed_brief: str,
    *,
    marketplace: str | None = None,
) -> bytes:
    """Build a full-frame editorial slide using only seller-confirmed copy."""
    try:
        formatted = format_marketplace_image(source_png, marketplace)
        source = Image.open(io.BytesIO(formatted)).convert("RGBA")
    except Exception as exc:
        raise ValueError("Не удалось подготовить основу инфографики.") from exc

    width, height = source.size
    scale = min(width, height) / 1200
    title, facts, palette_hint = _brief_content(confirmed_brief)
    ink = (31, 45, 37, 255)
    gold = (169, 132, 65, 255)
    accent = (*_product_accent(palette_hint)[:3], 255)
    result = source.copy().convert("RGBA")
    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))

    badge_match = re.search(
        r"(?<!\w)(\d+(?:[.,]\d+)?)\s*(мл|ml|л|l|г|кг)\b",
        " ".join((title, *facts, palette_hint)),
        flags=re.IGNORECASE,
    )
    badge_text = None
    if badge_match:
        badge_text = (badge_match.group(1).replace(",", "."), badge_match.group(2).casefold())

    card_facts = []
    for fact in facts:
        amount_pattern = re.escape(badge_text[0]).replace(r"\.", r"[.,]") if badge_text else ""
        if badge_text and re.search(
            rf"(?<!\w){amount_pattern}\s*{re.escape(badge_text[1])}\b",
            fact, flags=re.IGNORECASE,
        ):
            continue
        card_facts.append(fact)
    card_facts = card_facts[:3]

    def gradient_band(y: int, band_height: int, color, alpha_for_row) -> None:
        alpha = Image.new("L", (1, band_height), 0)
        alpha.putdata([max(0, min(255, int(alpha_for_row(row / max(1, band_height - 1)))))
                       for row in range(band_height)])
        band = Image.new("RGBA", (width, band_height), (*color, 0))
        band.putalpha(alpha.resize((width, band_height), Image.Resampling.BILINEAR))
        result.alpha_composite(band, (0, y))

    # Keep the generated product scene full-frame. Soft edge washes create
    # readable title/fact zones without shrinking the product into a side tile.
    header_height = int(height * 0.34)
    gradient_band(
        0, header_height, (249, 246, 238),
        lambda position: 236 if position < 0.48 else 236 * ((1 - position) / 0.52) ** 1.6,
    )
    footer_y = int(height * (0.78 if card_facts else 1.0))
    footer_height = height - footer_y
    if card_facts:
        gradient_band(
            footer_y, footer_height, (249, 246, 238),
            lambda position: 226 * position ** 1.35,
        )

    draw = ImageDraw.Draw(overlay)
    margin = int(width * 0.065)
    badge_diameter = int(min(width, height) * 0.145) if badge_text else 0
    badge_x = width - margin - badge_diameter
    badge_y = int(height * 0.045)
    title_width = width - 2 * margin - (badge_diameter + int(36 * scale) if badge_text else 0)

    kicker = "О ТОВАРЕ"
    kicker_font = _font(max(18, int(23 * scale)), bold=True)
    draw.text((margin, int(height * 0.055)), kicker, font=kicker_font, fill=(*accent[:3], 255))
    kicker_box = draw.textbbox((margin, int(height * 0.055)), kicker, font=kicker_font)
    line_y = kicker_box[3] + int(12 * scale)
    draw.rounded_rectangle(
        (margin, line_y, margin + int(76 * scale), line_y + max(3, int(4 * scale))),
        radius=max(1, int(2 * scale)), fill=gold,
    )

    title_text = title.upper()
    title_size = int(70 * scale)
    min_title_size = int(32 * scale)
    title_font = _serif_font(title_size)
    title_lines = _wrap_to_width(title_text, title_font, title_width)
    while (len(title_lines) > 3 or any(title_font.getlength(line) > title_width for line in title_lines)) and title_size > min_title_size:
        title_size -= max(1, int(2 * scale))
        title_font = _serif_font(title_size)
        title_lines = _wrap_to_width(title_text, title_font, title_width)
    title_line_height = int(title_size * 1.13)
    title_y = line_y + int(24 * scale)
    for index, line in enumerate(title_lines):
        draw.text((margin, title_y + index * title_line_height), line,
                  font=title_font, fill=ink)

    if badge_text:
        radius = badge_diameter // 2
        draw.ellipse(
            (badge_x + int(6 * scale), badge_y + int(8 * scale),
             badge_x + badge_diameter + int(6 * scale), badge_y + badge_diameter + int(8 * scale)),
            fill=(38, 31, 20, 32),
        )
        draw.ellipse(
            (badge_x, badge_y, badge_x + badge_diameter, badge_y + badge_diameter),
            fill=(255, 253, 247, 236), outline=(*gold[:3], 240), width=max(2, int(3 * scale)),
        )
        draw.ellipse(
            (badge_x + int(8 * scale), badge_y + int(8 * scale),
             badge_x + badge_diameter - int(8 * scale), badge_y + badge_diameter - int(8 * scale)),
            outline=(*gold[:3], 150), width=max(1, int(1.5 * scale)),
        )
        amount, unit = badge_text
        amount_font = _serif_font(int(54 * scale))
        unit_font = _font(int(25 * scale), bold=True)
        amount_box = draw.textbbox((0, 0), amount, font=amount_font)
        unit_box = draw.textbbox((0, 0), unit, font=unit_font)
        amount_x = badge_x + (badge_diameter - (amount_box[2] - amount_box[0])) // 2
        unit_x = badge_x + (badge_diameter - (unit_box[2] - unit_box[0])) // 2
        draw.text((amount_x, badge_y + int(36 * scale)), amount, font=amount_font, fill=ink)
        draw.text((unit_x, badge_y + int(94 * scale)), unit, font=unit_font, fill=ink)

    if card_facts:
        # One calm editorial panel keeps the facts together, like the reference
        # listing cards, without turning them into a row of UI buttons.
        card_margin = int(width * 0.055)
        card_width = width - 2 * card_margin
        card_height = int(188 * scale)
        card_y = height - int(36 * scale) - card_height
        card_x = card_margin
        draw.rounded_rectangle(
            (card_x + int(3 * scale), card_y + int(6 * scale),
             card_x + card_width + int(3 * scale), card_y + card_height + int(6 * scale)),
            radius=int(18 * scale), fill=(38, 42, 30, 20),
        )
        draw.rounded_rectangle(
            (card_x, card_y, card_x + card_width, card_y + card_height),
            radius=int(18 * scale), fill=(255, 253, 247, 238),
            outline=(*gold[:3], 210), width=max(1, int(2 * scale)),
        )
        label_font = _font(max(16, int(18 * scale)), bold=True)
        label_text = "ПОДТВЕРЖДЁННЫЕ ФАКТЫ"
        label_y = card_y + int(18 * scale)
        draw.text((card_x + int(28 * scale), label_y), label_text,
                  font=label_font, fill=(*accent[:3], 255))
        label_box = draw.textbbox((card_x + int(28 * scale), label_y), label_text, font=label_font)
        rule_y = label_box[3] + int(10 * scale)
        draw.line(
            (card_x + int(28 * scale), rule_y, card_x + card_width - int(28 * scale), rule_y),
            fill=(*gold[:3], 130), width=max(1, int(1.5 * scale)),
        )

        content_y = rule_y + int(12 * scale)
        content_height = card_y + card_height - int(18 * scale) - content_y
        cell_width = card_width / len(card_facts)
        card_font_size = int((29 if len(card_facts) < 3 else 26) * scale)
        card_font = _font(card_font_size)
        wrapped = []
        for fact in card_facts:
            lines = _wrap_to_width(fact, card_font, int(cell_width - 52 * scale))
            wrapped.append(lines)
        while any(len(lines) > 2 for lines in wrapped) and card_font_size > int(18 * scale):
            card_font_size -= max(1, int(1 * scale))
            card_font = _font(card_font_size)
            wrapped = [
                _wrap_to_width(fact, card_font, int(cell_width - 52 * scale))
                for fact in card_facts
            ]

        for index, lines in enumerate(wrapped):
            cell_left = card_x + int(index * cell_width)
            if index:
                divider_x = cell_left
                draw.line(
                    (divider_x, content_y + int(5 * scale),
                     divider_x, card_y + card_height - int(15 * scale)),
                    fill=(*gold[:3], 120), width=max(1, int(1 * scale)),
                )
            marker_x = cell_left + int(24 * scale)
            line_height = int(card_font_size * 1.18)
            total_height = len(lines) * line_height
            text_y = content_y + max(0, (content_height - total_height) // 2)
            marker_y = text_y + int(card_font_size * 0.62)
            draw.ellipse(
                (marker_x, marker_y, marker_x + int(7 * scale), marker_y + int(7 * scale)),
                fill=gold,
            )
            text_x = cell_left + int(42 * scale)
            for line_index, line in enumerate(lines[:2]):
                draw.text((text_x, text_y + line_index * line_height), line,
                          font=card_font, fill=ink)

    result.alpha_composite(overlay)
    result = result.convert("RGB")
    output = io.BytesIO()
    result.save(output, format="PNG", optimize=True)
    return output.getvalue()
