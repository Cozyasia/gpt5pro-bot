"""Deterministic PDF/PPTX exports of completed Work-mode decks."""
import io
import json
import os
from pathlib import Path

from PIL import Image, ImageOps
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from reportlab.lib.colors import HexColor
from reportlab.lib.utils import ImageReader
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.util import Pt

W, H = 960, 540
INK, MUTED, ACCENT, PAPER = "173354", "45617C", "1679A6", "F2F7FC"


def parse_deck(result):
    if isinstance(result, dict):
        result = next((result[k] for k in ("text", "answer", "output", "content") if isinstance(result.get(k), str)), result)
    if isinstance(result, str):
        raw = result.strip()
        if raw.startswith("~~~") or raw.startswith(chr(96) * 3):
            raw = raw.split("\n", 1)[-1].rsplit(raw[:3], 1)[0].strip()
        result = json.loads(raw)
    if not isinstance(result, dict) or not isinstance(result.get("slides"), list):
        raise ValueError("Ответ не содержит структуры презентации")
    slides = result["slides"]
    if not 1 <= len(slides) <= 24:
        raise ValueError("Презентация должна содержать от 1 до 24 слайдов")
    clean = []
    for slide in slides:
        if not isinstance(slide, dict):
            raise ValueError("Некорректный слайд")
        title = slide.get("title")
        bullets = slide.get("bullets")
        photo = slide.get("photo")
        if not isinstance(title, str) or not title.strip() or len(title) > 120:
            raise ValueError("Заголовок слайда должен содержать 1–120 символов")
        if not isinstance(bullets, list) or not 1 <= len(bullets) <= 6 or any(not isinstance(b, str) or not b.strip() or len(b) > 220 for b in bullets):
            raise ValueError("На слайде должно быть 1–6 тезисов, до 220 символов каждый")
        if photo is not None and (type(photo) is not int or photo < 1):
            raise ValueError("Некорректный номер фотографии")
        notes = slide.get("notes", "")
        clean.append({"title": title.strip(), "bullets": [b.strip() for b in bullets], "photo": photo, "notes": notes[:2000] if isinstance(notes, str) else ""})
    return clean


def _font():
    if "NeyronixDeck" not in pdfmetrics.getRegisteredFontNames():
        candidates = [
            os.getenv("NEYRONIX_DECK_FONT", ""),
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
            "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
        ]
        for path in candidates:
            if path and Path(path).is_file():
                font = TTFont("NeyronixDeck", path)
                if 0x0410 in font.face.charWidths and 0x044F in font.face.charWidths:
                    pdfmetrics.registerFont(font)
                    break
        else:
            raise RuntimeError("На сервере не установлен шрифт с кириллицей")
    return "NeyronixDeck"


def _wrap(text, size, width):
    font = _font()
    lines = []
    for paragraph in text.splitlines() or [""]:
        line = ""
        for word in paragraph.split():
            test = (line + " " + word).strip()
            if pdfmetrics.stringWidth(test, font, size) <= width:
                line = test
                continue
            if line:
                lines.append(line)
            line = ""
            for char in word:
                if line and pdfmetrics.stringWidth(line + char, font, size) > width:
                    lines.append(line)
                    line = ""
                line += char
        if line:
            lines.append(line)
    return lines or [""]


def _layout(slide, has_photo):
    title = _wrap(slide["title"], 29, W - 100)
    if len(title) > 3:
        raise ValueError("Заголовок слишком длинный для слайда")
    top = 72 + 35 * len(title) + 22
    width = 410 if has_photo else 850
    for size in range(22, 13, -1):
        blocks = [_wrap(b, size, width - 25) for b in slide["bullets"]]
        step = size * 1.35
        if sum(len(b) * step + 11 for b in blocks) <= H - 55 - top:
            return title, blocks, top, size, step
    raise ValueError("Слишком много текста на слайде. Сократите тезисы.")


def _photo(path):
    with Image.open(path) as src:
        if src.width * src.height > 40_000_000:
            raise ValueError("Фотография слишком большая")
        image = ImageOps.exif_transpose(src).convert("RGB")
        image.thumbnail((1600, 1200))
        out = io.BytesIO()
        image.save(out, format="JPEG", quality=88)
        return out.getvalue(), image.width, image.height


def render_deck(slides, photos, fmt):
    """photos are ordered owned local file paths, resolved by the API."""
    _font()
    out = io.BytesIO()
    if fmt == "pdf":
        doc = canvas.Canvas(out, pagesize=(W, H))
    elif fmt == "pptx":
        doc = Presentation()
        doc.slide_width, doc.slide_height = Pt(W), Pt(H)
    else:
        raise ValueError("Неизвестный формат")
    cache = {}
    for number, item in enumerate(slides, 1):
        photo_index = item["photo"]
        photo = None
        if photo_index is not None:
            if photo_index > len(photos):
                raise ValueError("Слайд ссылается на отсутствующую фотографию")
            if photo_index not in cache:
                cache[photo_index] = _photo(photos[photo_index - 1])
            photo = cache[photo_index]
        title, blocks, top, size, step = _layout(item, photo is not None)
        if fmt == "pdf":
            doc.setFillColor(HexColor("#" + PAPER))
            doc.rect(0, 0, W, H, fill=1, stroke=0)
            def label(value, x, y, font_size, color):
                doc.setFillColor(HexColor("#" + color))
                doc.setFont(_font(), font_size)
                doc.drawString(x, H - y - font_size, value)
        else:
            slide = doc.slides.add_slide(doc.slide_layouts[6])
            slide.background.fill.solid()
            slide.background.fill.fore_color.rgb = RGBColor.from_string(PAPER)
            def label(value, x, y, font_size, color):
                box = slide.shapes.add_textbox(Pt(x), Pt(y), Pt(W-x-20), Pt(font_size*1.35))
                tf = box.text_frame
                tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
                tf.word_wrap = False
                p = tf.paragraphs[0]
                p.text = value
                p.font.name = "Arial"
                p.font.size = Pt(font_size)
                p.font.color.rgb = RGBColor.from_string(color)
        label("NEYRONIX  /  WORK STUDIO", 48, 25, 12, ACCENT)
        for i, line in enumerate(title):
            label(line, 48, 72 + i*35, 29, INK)
        y = top
        for block in blocks:
            label("•", 49, y, size, ACCENT)
            for line in block:
                label(line, 73, y, size, INK)
                y += step
            y += 11
        if photo:
            data, iw, ih = photo
            scale = min(390 / iw, (H - 65 - top) / ih)
            dw, dh = iw * scale, ih * scale
            x, py = 510 + (390 - dw)/2, top + (H - 65 - top - dh)/2
            if fmt == "pdf":
                doc.drawImage(ImageReader(io.BytesIO(data)), x, H-py-dh, dw, dh)
            else:
                slide.shapes.add_picture(io.BytesIO(data), Pt(x), Pt(py), Pt(dw), Pt(dh))
        label(f"{number:02d} / {len(slides):02d}", 48, H-35, 12, MUTED)
        if fmt == "pdf":
            doc.showPage()
        elif item["notes"]:
            slide.notes_slide.notes_text_frame.text = item["notes"]
    if fmt == "pdf":
        doc.save()
    else:
        doc.save(out)
    return out.getvalue()
