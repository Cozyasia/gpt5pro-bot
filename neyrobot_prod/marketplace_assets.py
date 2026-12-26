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
        r"(?<!\d),|,(?!\d)|[;\n]+|\s+[·•]\s+|(?<=[.!?])\s+",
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
        # Use the seller's explicitly chosen infographic facts as a single
        # source of truth. Do not silently append other brief fields: those can
        # contain transcription errors or information the seller chose not to
        # feature. Fall back only when the facts step was skipped: exact specs
        # (volume, size, material) first, then the additional notes.
        facts = selected or (exact + extras)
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


def brief_fact_conflicts(brief: str) -> list[str]:
    """Find explicitly labelled infographic claims that contradict the specs."""
    labels = {
        "материал": "Материал",
        "цвет": "Цвет",
        "объём": "Объём",
        "объем": "Объём",
        "размер": "Размер",
        "комплектация": "Комплектация",
        "совместимость": "Совместимость",
    }
    exact: dict[str, list[str]] = {}
    fact_lines: list[str] = []
    section = ""

    def claim(line: str):
        value = re.sub(r"\s+", " ", str(line or "")).strip()
        match = re.match(
            r"^(материал|цвет|объём|объем|размер|комплектация|совместимость)"
            r"(?:\s*[:\-]\s*|\s+)(.+)$",
            value,
            flags=re.IGNORECASE,
        )
        if not match:
            return None
        key = match.group(1).casefold()
        if key == "объем":
            key = "объём"
        return key, _clean(match.group(2))

    for raw_line in str(brief or "").splitlines():
        line = re.sub(r"\s+", " ", raw_line).strip()
        if not line:
            continue
        label, separator, value = line.partition(":")
        label_key = label.strip().casefold()
        if separator and label.strip() == "Точные характеристики":
            section = "exact"
            if value.strip():
                parsed = claim(value.strip())
                if parsed:
                    exact.setdefault(parsed[0], []).append(parsed[1])
        elif separator and label.strip() == "Факты для инфографики":
            section = "facts"
            if value.strip():
                fact_lines.append(value.strip())
        elif separator and label_key in {"дополнительные сведения", "факты для инфографики"}:
            section = "facts"
            if value.strip():
                fact_lines.append(value.strip())
        elif separator and label_key in labels and section == "facts":
            fact_lines.append(line)
        elif separator and label_key in labels:
            canonical_key = "объём" if label_key == "объем" else label_key
            exact.setdefault(canonical_key, []).append(_clean(value))
            section = ""
        elif separator and label_key in {
            "товар", "дополнительные сведения", "визуальный стиль и ограничения",
            "покупатель и сценарий", "фотографий", "фотографии", "количество фото",
            "правила макета", "площадка", "формат", "длительность", "сценарий",
        }:
            section = ""
        elif section == "exact":
            parsed = claim(line)
            if parsed:
                exact.setdefault(parsed[0], []).append(parsed[1])
        elif section == "facts":
            fact_lines.append(line)

    conflicts = []
    seen = set()
    for raw_fact in fact_lines:
        parsed = claim(raw_fact)
        if not parsed:
            continue
        key, proposed = parsed
        confirmed = exact.get(key, [])
        if not confirmed:
            continue
        def normalize(value):
            text = str(value or "").casefold().replace("ё", "е")
            # Treat Russian decimal commas and decimal points consistently.
            text = re.sub(r"(?<=\d)[,.](?=\d)", ".", text)
            # Normalize compact values such as “50мл” to “50 мл”.
            text = re.sub(r"(?<=\d)(?=[a-zа-я])", " ", text)
            return " ".join(re.sub(r"[^\w]+", " ", text).split())

        def contains_complete_value(container, value):
            container_key = normalize(container)
            value_key = normalize(value)
            return bool(value_key and f" {value_key} " in f" {container_key} ")

        if any(
            contains_complete_value(value, proposed)
            or contains_complete_value(proposed, value)
            for value in confirmed if normalize(value)
        ):
            continue
        confirmed_text = " / ".join(dict.fromkeys(confirmed))
        message = f"{labels[key]}: «{proposed}» не совпадает с подтверждённым значением «{confirmed_text}»"
        if message not in seen:
            seen.add(message)
            conflicts.append(message)
    return conflicts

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
    """Overlay confirmed product facts on the full-frame product photograph."""
    from PIL import Image, ImageDraw

    try:
        formatted = format_marketplace_image(source_png, marketplace)
        source = Image.open(io.BytesIO(formatted)).convert("RGBA")
    except Exception as exc:
        raise ValueError("Не удалось подготовить основу инфографики.") from exc

    width, height = source.size
    scale = min(width, height) / 1200
    title, facts, palette_hint = _brief_content(confirmed_brief)
    accent = _product_accent(palette_hint)
    margin = max(34, int(width * 0.055))

    # Keep the generated product photograph edge-to-edge at its original scale.
    # Soft fades improve text contrast without replacing the scene with a blank
    # white canvas or shrinking the product into a framed tile.
    canvas = source.copy()
    fades = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    fade_draw = ImageDraw.Draw(fades)
    top_height = max(1, int(height * 0.23))
    bottom_start = int(height * 0.78)
    for y in range(top_height):
        progress = y / top_height
        alpha = int(150 * (1 - progress) ** 2)
        if alpha:
            fade_draw.line((0, y, width, y), fill=(7, 24, 18, alpha))
    for y in range(bottom_start, height):
        progress = (y - bottom_start) / max(1, height - bottom_start)
        alpha = int(190 * progress ** 1.35)
        if alpha:
            fade_draw.line((0, y, width, y), fill=(7, 24, 18, alpha))
    canvas = Image.alpha_composite(canvas, fades)
    draw = ImageDraw.Draw(canvas, "RGBA")

    # The title sits over the source image; it never creates an empty text
    # column beside a reduced product photo.
    title_size = max(34, int(54 * scale))
    min_title_size = max(28, int(38 * scale))
    title_font = _font(title_size, bold=True)
    title_width = width - margin * 2
    title_lines = _wrap_to_width(title, title_font, title_width)
    while (
        (len(title_lines) > 3 or any(title_font.getlength(line) > title_width for line in title_lines))
        and title_size > min_title_size
    ):
        title_size -= max(1, int(2 * scale))
        title_font = _font(title_size, bold=True)
        title_lines = _wrap_to_width(title, title_font, title_width)

    title_line_height = int(title_size * 1.16)
    for index, line in enumerate(title_lines[:3]):
        y = margin + index * title_line_height
        draw.text((margin + 2, y + 3), line, font=title_font, fill=(0, 0, 0, 155))
        draw.text((margin, y), line, font=title_font, fill=(255, 255, 255, 255))

    # Use compact translucent callouts over the bottom of the same photograph.
    # Their contents come only from the seller-confirmed brief.
    card_facts = facts[:3]
    if card_facts:
        gap = max(12, int(18 * scale))
        chip_width = (width - margin * 2 - gap * (len(card_facts) - 1)) // len(card_facts)
        body_size = max(20, int(29 * scale))
        min_body_size = max(18, int(23 * scale))
        padding_x = max(12, int(18 * scale))
        padding_y = max(12, int(18 * scale))
        max_fact_width = chip_width - padding_x * 2
        while True:
            body_font = _font(body_size, bold=True)
            wrapped_facts = [
                _wrap_to_width(fact, body_font, max_fact_width)
                for fact in card_facts
            ]
            if all(len(lines) <= 2 for lines in wrapped_facts) or body_size <= min_body_size:
                break
            body_size -= max(1, int(2 * scale))

        body_font = _font(body_size, bold=True)
        line_height = int(body_size * 1.2)
        chip_height = max(
            int(118 * scale),
            max(len(lines) for lines in wrapped_facts) * line_height + padding_y * 2,
        )
        chip_y = height - margin - chip_height
        for index, lines in enumerate(wrapped_facts):
            chip_x = margin + index * (chip_width + gap)
            draw.rounded_rectangle(
                (chip_x, chip_y, chip_x + chip_width, chip_y + chip_height),
                radius=max(12, int(22 * scale)),
                fill=(*accent[:3], 218),
                outline=(255, 255, 255, 155),
                width=max(1, int(2 * scale)),
            )
            text_height = len(lines) * line_height
            text_y = chip_y + (chip_height - text_height) // 2
            for line_index, line in enumerate(lines):
                text_x = chip_x + (chip_width - body_font.getlength(line)) / 2
                draw.text(
                    (text_x, text_y + line_index * line_height),
                    line,
                    font=body_font,
                    fill=(255, 255, 255, 255),
                )

    output = io.BytesIO()
    canvas.convert("RGB").save(output, format="PNG", optimize=True)
    return output.getvalue()
