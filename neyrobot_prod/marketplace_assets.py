"""Deterministic post-processing for marketplace deliverables."""
from __future__ import annotations

import io
import textwrap

from PIL import Image, ImageDraw, ImageFont


_FONT_PATHS = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
)


def _font(size: int):
    for path in _FONT_PATHS:
        try:
            return ImageFont.truetype(path, size=size)
        except OSError:
            continue
    return ImageFont.load_default()


def _brief_lines(brief: str) -> list[str]:
    """Overlay only product facts the seller supplied; omit visual directions."""
    recognized = {}
    for raw_line in str(brief or "").splitlines():
        label, separator, value = raw_line.partition(":")
        if separator and label.strip() in {
            "Товар",
            "Точные характеристики",
            "Дополнительные сведения",
        }:
            recognized[label.strip()] = value.strip()
    if recognized:
        values = [
            recognized.get(label, "")
            for label in (
                "Товар",
                "Точные характеристики",
                "Дополнительные сведения",
            )
        ]
        normalized = " · ".join(value for value in values if value)
    else:
        normalized = " ".join(str(brief or "").split())
    if not normalized:
        raise ValueError("Для инфографики нужен подтверждённый текст.")
    return textwrap.wrap(
        normalized, width=22, break_long_words=False, break_on_hyphens=False
    )[:7]


def build_infographic(source_png: bytes, confirmed_brief: str) -> bytes:
    """Overlay seller-confirmed Russian facts locally, never AI-generated text."""
    try:
        source = Image.open(io.BytesIO(source_png)).convert("RGBA")
    except Exception as exc:
        raise ValueError("Не удалось подготовить основу инфографики.") from exc
    source = source.resize((1024, 1024), Image.Resampling.LANCZOS)
    overlay = Image.new("RGBA", source.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    draw.rounded_rectangle((500, 70, 980, 954), radius=32, fill=(255, 255, 255, 235))
    draw.text((548, 120), "Подтверждённые факты", font=_font(34), fill=(24, 24, 28, 255))
    y = 205
    body = _font(30)
    for line in _brief_lines(confirmed_brief):
        draw.ellipse((540, y + 10, 552, y + 22), fill=(109, 65, 210, 255))
        draw.text((572, y), line, font=body, fill=(34, 34, 38, 255))
        y += 82
    result = Image.alpha_composite(source, overlay).convert("RGB")
    output = io.BytesIO()
    result.save(output, format="PNG", optimize=True)
    return output.getvalue()
