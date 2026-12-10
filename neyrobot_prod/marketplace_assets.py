"""Deterministic post-processing for marketplace deliverables."""
from __future__ import annotations

import io
import re

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps, ImageStat

from .marketplace_profiles import marketplace_profile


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
    """Return a title, up to three print-safe facts, and product-colour hints."""
    recognized = {}
    labels = {
        "Товар",
        "Точные характеристики",
        "Дополнительные сведения",
        "Факты для инфографики",
    }
    for raw_line in str(brief or "").splitlines():
        label, separator, value = raw_line.partition(":")
        if separator and label.strip() in labels:
            recognized[label.strip()] = value.strip()

    if recognized:
        title = _clean(recognized.get("Товар", ""))
        exact = _split_facts(recognized.get("Точные характеристики", ""))
        extra_text = recognized.get("Факты для инфографики", "") or recognized.get("Дополнительные сведения", "")
        extra = _split_facts(extra_text)
        palette_hint = " ".join((title, recognized.get("Точные характеристики", "")))
        # Seller-selected benefits lead; fill remaining space with exact specs.
        facts = extra[:3]
        if len(facts) < 3:
            facts.extend(exact[: 3 - len(facts)])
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


def _marketplace_accent(marketplace: str | None, product_accent):
    profile = marketplace_profile(marketplace)
    return profile.accent or product_accent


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
    """Overlay exact, seller-confirmed text in a legible platform-aware layout."""
    try:
        formatted = format_marketplace_image(source_png, marketplace)
        source = Image.open(io.BytesIO(formatted)).convert("RGBA")
    except Exception as exc:
        raise ValueError("Не удалось подготовить основу инфографики.") from exc

    width, height = source.size
    scale = min(width, height) / 1200
    title, facts, palette_hint = _brief_content(confirmed_brief)
    product_accent = _product_accent(palette_hint)
    platform_accent = _marketplace_accent(marketplace, product_accent)

    # Keep the first delivered image as a clean, full-size product photo. The
    # second infographic is a separate layout: show the same photo in a clear
    # left-side frame and put verified copy on a quiet panel to the right.
    canvas = Image.new("RGBA", (width, height), (248, 249, 247, 255))
    photo_box = (int(width * 0.035), int(height * 0.045),
                 int(width * 0.56), int(height * 0.955))
    photo_width = photo_box[2] - photo_box[0]
    photo_height = photo_box[3] - photo_box[1]
    photo = ImageOps.contain(
        source.convert("RGB"),
        (photo_width, photo_height),
        method=Image.Resampling.LANCZOS,
    ).convert("RGBA")
    photo_x = photo_box[0] + (photo_width - photo.width) // 2
    photo_y = photo_box[1] + (photo_height - photo.height) // 2
    photo_rect = (photo_x, photo_y, photo_x + photo.width - 1, photo_y + photo.height - 1)

    shadow = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    shadow_draw = ImageDraw.Draw(shadow)
    radius = max(10, int(22 * scale))
    shadow_draw.rounded_rectangle(
        (photo_rect[0] + int(8 * scale), photo_rect[1] + int(12 * scale),
         photo_rect[2] + int(8 * scale), photo_rect[3] + int(12 * scale)),
        radius=radius,
        fill=(26, 34, 39, 38),
    )
    canvas.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(max(5, int(12 * scale)))))
    mask = Image.new("L", photo.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        (0, 0, photo.width - 1, photo.height - 1), radius=radius, fill=255
    )
    canvas.paste(photo, (photo_x, photo_y), mask)
    ImageDraw.Draw(canvas).rounded_rectangle(
        photo_rect,
        radius=radius,
        outline=(*platform_accent[:3], 130),
        width=max(2, int(3 * scale)),
    )
    source = canvas

    overlay = Image.new("RGBA", source.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    # Keep the main cover clean; use a fine marketplace-colour frame only on
    # the separate infographic slide.
    frame_pad = max(5, int(12 * scale))
    draw.rounded_rectangle(
        (frame_pad, frame_pad, width - frame_pad - 1, height - frame_pad - 1),
        radius=int(20 * scale),
        outline=(*platform_accent[:3], 150),
        width=max(2, int(4 * scale)),
    )

    # Keep the accent and optional contrast card local to the text area.
    panel = (int(width * 0.59), int(height * 0.035), int(width * 0.98), int(height * 0.965))
    left = panel[0] + int(38 * scale)
    right = panel[2] - int(30 * scale)
    text_width = max(1, right - left)
    mean_rgb, background_variation = _background_summary(
        source, (panel[0] + int(20 * scale), panel[1] + int(20 * scale),
                 panel[2] - int(14 * scale), panel[3] - int(20 * scale))
    )
    mean_luminance = _relative_luminance(mean_rgb)
    product_contrast = _contrast_ratio(product_accent[:3], mean_rgb)
    safe_ink = (24, 34, 39) if mean_luminance >= 0.5 else (248, 249, 246)
    ink_color = product_accent[:3] if product_contrast >= 4.5 else safe_ink
    use_panel = background_variation > 38 or _contrast_ratio(ink_color, mean_rgb) < 4.5

    if use_panel:
        light_panel = mean_luminance >= 0.5
        draw.rounded_rectangle(
            (panel[0] + int(5 * scale), panel[1] + int(7 * scale),
             panel[2] + int(5 * scale), panel[3] + int(7 * scale)),
            radius=int(28 * scale),
            fill=(18, 30, 35, 20),
        )
        draw.rounded_rectangle(
            panel,
            radius=int(26 * scale),
            fill=(255, 254, 250, 226) if light_panel else (15, 25, 33, 218),
            outline=(*platform_accent[:3], 115),
            width=max(1, int(2 * scale)),
        )
        draw.rounded_rectangle(
            (panel[0] + int(2 * scale), panel[1] + int(24 * scale),
             panel[0] + int(8 * scale), panel[3] - int(24 * scale)),
            radius=max(1, int(3 * scale)),
            fill=product_accent,
        )
        ink_color = (25, 34, 39) if light_panel else (248, 249, 246)
    else:
        draw.rounded_rectangle(
            (left, panel[1] + int(4 * scale), right, panel[1] + int(9 * scale)),
            radius=max(1, int(3 * scale)),
            fill=(*platform_accent[:3], 210),
        )

    bullet_color = product_accent[:3] if product_contrast >= 3 else ink_color
    kicker_size = max(18, int(22 * scale))
    kicker = _font(kicker_size, bold=True)
    draw.text((left, panel[1] + int(36 * scale)), "ВАЖНОЕ О ТОВАРЕ",
              font=kicker, fill=(*ink_color, 245))

    title_size = max(36, int(52 * scale))
    title_font = _font(title_size, bold=True)
    title_lines = _wrap_to_width(title, title_font, text_width)
    while len(title_lines) > 3 and title_font.size > max(26, int(34 * scale)):
        title_font = _font(title_font.size - max(1, int(2 * scale)), bold=True)
        title_lines = _wrap_to_width(title, title_font, text_width)

    y = panel[1] + int(92 * scale)
    title_line_height = title_font.size + int(11 * scale)
    for line in title_lines[:3]:
        draw.text((left, y), line, font=title_font, fill=(*ink_color, 255))
        y += title_line_height

    divider_y = y + int(16 * scale)
    draw.rounded_rectangle(
        (left, divider_y, min(right, left + int(110 * scale)), divider_y + max(4, int(6 * scale))),
        radius=max(1, int(3 * scale)),
        fill=product_accent,
    )
    section_y = divider_y + int(32 * scale)
    section_font = _font(max(14, int(16 * scale)), bold=True)
    draw.text((left, section_y), "ПОДТВЕРЖДЁННЫЕ ФАКТЫ",
              font=section_font, fill=(*ink_color, 225))

    if facts:
        facts_start = section_y + int(58 * scale)
        bottom = panel[3] - int(38 * scale)
        body_size = max(34, int(46 * scale))
        minimum_size = max(30, int(36 * scale))
        while body_size > minimum_size:
            body_font = _font(body_size)
            wrapped = [_wrap_to_width(fact, body_font, text_width - int(38 * scale)) for fact in facts]
            line_height = body_size + int(11 * scale)
            required_height = sum(max(1, len(lines)) * line_height for lines in wrapped)
            required_height += max(0, len(facts) - 1) * int(28 * scale)
            if required_height <= bottom - facts_start:
                break
            body_size -= max(1, int(1 * scale))
        body_font = _font(body_size)
        wrapped = [_wrap_to_width(fact, body_font, text_width - int(38 * scale)) for fact in facts]
        line_height = body_size + int(11 * scale)
        row_gap = int(28 * scale)

        y = facts_start
        bullet_x = left
        text_x = left + int(28 * scale)
        for lines in wrapped[:3]:
            draw.ellipse(
                (bullet_x, y + max(int(7 * scale), body_size // 3),
                 bullet_x + int(11 * scale), y + max(int(18 * scale), body_size // 3 + int(11 * scale))),
                fill=bullet_color,
            )
            for line_index, line in enumerate(lines):
                draw.text((text_x, y + line_index * line_height), line,
                          font=body_font, fill=(*ink_color, 255))
            y += max(1, len(lines)) * line_height + row_gap

    result = Image.alpha_composite(source, overlay).convert("RGB")
    output = io.BytesIO()
    result.save(output, format="PNG", optimize=True)
    return output.getvalue()
