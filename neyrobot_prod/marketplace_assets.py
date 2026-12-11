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
        # feature. Fall back only when the facts step was skipped.
        facts = selected or extras or exact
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
    """Overlay confirmed facts on the full photo, without a panel, frame, or canvas."""
    from PIL import Image, ImageDraw, ImageOps

    try:
        with Image.open(io.BytesIO(source_png)) as original:
            source = ImageOps.exif_transpose(original).convert("RGBA")
    except Exception as exc:
        raise ValueError("Не удалось подготовить основу инфографики.") from exc

    width, height = source.size
    scale = max(0.55, min(1.5, min(width, height) / 1200))
    margin = max(22, int(min(width, height) * 0.045))
    title, facts, _ = _brief_content(confirmed_brief)

    canvas = source.copy()
    draw = ImageDraw.Draw(canvas)
    outline_width = max(2, int(2 * scale))

    def draw_overlay_text(x: int, y: int, text: str, font) -> None:
        # Contrast is provided by a narrow outline around the letters only.
        draw.text(
            (x + 2, y + 2),
            text,
            font=font,
            fill=(0, 0, 0, 110),
            stroke_width=outline_width + 1,
            stroke_fill=(0, 0, 0, 95),
        )
        draw.text(
            (x, y),
            text,
            font=font,
            fill=(20, 67, 48, 255),
            stroke_width=outline_width,
            stroke_fill=(255, 255, 255, 245),
        )

    text_width = max(1, width - margin * 2)
    title_size = max(24, int(46 * scale))
    min_title_size = max(19, int(28 * scale))
    title_font = _font(title_size, bold=True)
    title_lines = _wrap_to_width(title, title_font, text_width)
    while (
        (len(title_lines) > 3 or any(title_font.getlength(line) > text_width for line in title_lines))
        and title_size > min_title_size
    ):
        title_size = max(min_title_size, title_size - max(1, int(2 * scale)))
        title_font = _font(title_size, bold=True)
        title_lines = _wrap_to_width(title, title_font, text_width)

    body_size = max(18, int(28 * scale))
    min_body_size = max(16, int(20 * scale))
    fact_gap = max(6, int(9 * scale))
    title_gap = max(10, int(16 * scale))

    def fact_layout(size: int):
        font = _font(size, bold=True)
        wrapped = [
            _wrap_to_width(fact, font, max(1, text_width - int(18 * scale)))
            for fact in facts[:3]
        ]
        line_height = int(size * 1.2)
        total_height = sum(len(lines) * line_height for lines in wrapped)
        total_height += max(0, len(wrapped) - 1) * fact_gap
        return font, wrapped, line_height, total_height

    title_line_height = int(title_size * 1.12)
    body_font, wrapped_facts, fact_line_height, facts_height = fact_layout(body_size)
    max_text_height = int(height * 0.45)
    while (
        margin + len(title_lines) * title_line_height + title_gap + facts_height > max_text_height
        and body_size > min_body_size
    ):
        body_size = max(min_body_size, body_size - max(1, int(2 * scale)))
        body_font, wrapped_facts, fact_line_height, facts_height = fact_layout(body_size)
    while (
        margin + len(title_lines) * title_line_height + title_gap + facts_height > max_text_height
        and title_size > min_title_size
    ):
        title_size = max(min_title_size, title_size - max(1, int(2 * scale)))
        title_font = _font(title_size, bold=True)
        title_lines = _wrap_to_width(title, title_font, text_width)
        title_line_height = int(title_size * 1.12)

    # Keep every label in the upper photo area; never reserve or paint a lower strip.
    y = margin
    for line in title_lines[:3]:
        draw_overlay_text(margin, y, line, title_font)
        y += title_line_height
    if wrapped_facts:
        y += title_gap
        for lines in wrapped_facts:
            for line_index, line in enumerate(lines):
                prefix = "• " if line_index == 0 else "  "
                draw_overlay_text(margin, y, prefix + line, body_font)
                y += fact_line_height
            y += fact_gap

    output = io.BytesIO()
    canvas.convert("RGB").save(output, format="PNG", optimize=True)
    return output.getvalue()