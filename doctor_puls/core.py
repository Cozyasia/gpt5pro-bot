"""Логика без Telegram: опасные признаки, разметка ответа, чтение PDF, отчёт."""
import base64, html, io, json, re, time
from dataclasses import dataclass, field
from pathlib import Path
import diary, geo, i18n

NOTE = ("⚕️ Это предположение ИИ-доктора. Для окончательной и достоверной "
        "информации проконсультируйтесь с врачом.")
RX_NOTE = ("💊 Препараты названы как предположение. Чтобы купить и принимать "
           "рецептурные, нужен врач: он подтвердит или опровергнет это "
           "предположение, подберёт дозу и выпишет действующий рецепт.")
URGENT = ("🚨 Похоже на опасный признак. Если это происходит сейчас, позвоните "
          "103 или 112, не дожидаясь моего ответа. Я пока подготовлю заключение.")
CRISIS = ("Мне очень жаль, что вам сейчас так тяжело. Если есть опасность, "
          "позвоните 112 и попросите кого-то из близких побыть рядом. "
          "Я сейчас отвечу.")

_DANGER = [
    r"(бол\w*|дав\w*|жж\w*|сжима\w*)[^.!?\n]{0,25}груд", r"груд\w*[^.!?\n]{0,15}(бол|дав|жж|сжима)",
    r"задыха|удушь|не могу дышать|нечем дышать", r"перекос\w* (лиц|рот)|лицо перекос",
    r"(онемел|отнял|не слуша)\w*[^.!?\n]{0,20}(рук|ног)", r"потерял\w* сознани|судорог",
    r"рвот\w*[^.!?\n]{0,15}кров|ч[её]рн\w* стул", r"(от[её]к|опух)\w*[^.!?\n]{0,15}(горл|губ|язык|лиц)",
    r"передозиров|отравил",
    r"chest (is )?(pain|hurt|tight|pressure|ache|crush)|(pain|pressure|tightness|squeezing|ache|crushing|hurts?)[^.!?\n]{0,25}\bchest", r"(can'?t|cannot|hard to|trouble|difficulty|struggl\w+)\s+(to )?breath|short(ness)? of breath|suffocat|chok(e|ing)",
    r"face[^.!?\n]{0,15}droop|droop\w*[^.!?\n]{0,15}face|slurred speech|can'?t speak|stroke symptoms", r"(numb|weak|can'?t move|paraly)\w*[^.!?\n]{0,25}\b(arm|leg|side|hand)\b|\b(arm|leg|hand)\b[^.!?\n]{0,15}(numb|paraly)",
    r"passed out|faint(ed|ing)|lost consciousness|unconscious|seizure|convulsion", r"(vomit|throw\w* up|cough)\w*[^.!?\n]{0,15}blood|black (tarry )?stool|blood in (my )?stool", r"(swollen|swelling|swelled)[^.!?\n]{0,20}(throat|tongue|lips?|face)|(throat|tongue|lips?|face)[^.!?\n]{0,15}swell|anaphyla",
    r"overdos|poison(ed|ing)|worst headache",
]
_CRISIS = r"не хочу (больше )?жить|покончить с собой|суицид|самоуби|убить себя|навредить себе|kill myself|suicid|end my life|don'?t want to (live|be alive)|want to die|hurt(ing)? myself|self.?harm"

def _hit(p, t):
    for m in re.finditer(p, t):
        if not re.search(r"\b(нет|без|не было|никак\w+|no|not|without|never|don'?t have|deny|denies)\s+(any\s+)?(\w+\s+)?$", t[:m.start()]):
            return True
    return False

def is_crisis(text): return bool(re.search(_CRISIS, (text or "").lower()))
def is_danger(text): return any(_hit(p, (text or "").lower()) for p in _DANGER)

@dataclass
class Session:
    history: list = field(default_factory=list)
    pending: list = field(default_factory=list)
    report: str = ""
    files: list = field(default_factory=list)
    saved: bool = False
    new: bool = True
    wait: str = ""
    kind: str = ""
    asked: bool = False
    patient: str = ""
    offered: str = ""
    zoomed: set = field(default_factory=set)
    drug: list = field(default_factory=list)
    consent: bool = False
    busy: bool = False
    seen: float = field(default_factory=time.time)
    def clear(self):
        self.history.clear(); self.pending.clear(); self.report = ""
        self.files = []; self.saved = False; self.new = True; self.wait = ""; self.kind = ""; self.asked = False; self.patient = self.offered = ""; self.zoomed = set(); self.drug = []

def parse_answer(raw, rx_note=True):
    """-> (текст, это_разбор). Приписки ставит код, а не модель."""
    report = "[[РАЗБОР]]" in raw
    rx = rx_note and ("[[РЕЦЕПТ]]" in raw or bool(re.search(r"\bрецептурн", raw.lower())))
    text = re.sub(r"\[\[(РАЗБОР|РЕЦЕПТ|ГОТОВО|ПАЦИЕНТ)[^\]]*\]\]", "", raw).strip()
    if report or rx or len(text) > 700:
        long = len(text) > 700
        text += "\n\n" + (RX_NOTE + "\n\n" if rx else "") + NOTE
        report = report or long
    return text, report

def patient(raw):
    m = re.search(r"\[\[ПАЦИЕНТ:\s*([^\]]{2,60})\]\]", raw)
    n = re.sub(r"\s+", " ", m.group(1)).strip() if m else ""
    return n if re.fullmatch(r"[A-Za-zА-Яа-яЁё][A-Za-zА-Яа-яЁё .\-]+", n) else ""

def same_person(a, b):
    """«Иванова А. П.» и «Иванова Анна» считаем одним человеком, «Иванова А.» и «Иванова М.» разными."""
    w = lambda x: re.findall(r"[a-zа-я\-]+", x.lower().replace("ё", "е"))
    a, b = w(a), w(b)
    return bool(a and b) and a[0] == b[0] and all(x[0] == y[0] and (min(len(x), len(y)) == 1 or x == y) for x, y in zip(a[1:], b[1:]))

def is_urgent(text): return bool(re.search(r"(?i)(звон\w*|вызов\w*|вызыв\w*|скор\w+|call|dial|ambulance)[^.\n]{0,60}\b\d{3,4}\b|\b(103|911|1669)\b(?! ?(г/|мг|ммоль|нг|мкмоль|g/|mg|mmol|ng))|emergency (number|services)|номер\w* экстренн|call an ambulance", text[:400]))
def sos_fit(text, country):
    """Готовые тексты для другой страны: меняем только номер после «звоните», цифры анализов не трогаем."""
    if not text or country in ("", "ru", None): return text
    n = geo.number(country) or "по местному номеру экстренной помощи"
    return re.sub(r"(?i)((?:по)?звон\w+\s+|срочная помощь: )(?:103 или 112|103|112)\b", lambda m: m[1] + n, text)

def chunks(text, size=3500):
    out, cur = [], ""
    for line in text.split("\n"):
        while len(line) > size:
            if cur: out.append(cur); cur = ""
            out.append(line[:size]); line = line[size:]
        if len(cur) + len(line) + 1 > size:
            out.append(cur); cur = ""
        cur += ("\n" if cur else "") + line
    if cur.strip(): out.append(cur)
    return out

def to_html(text):
    return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", html.escape(text, quote=False))

def image_part(data, mime="image/jpeg"):
    return {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{base64.b64encode(data).decode()}", "detail": "high"}}

def pdf_parts(data, max_pages=12):
    """Текстовый PDF читаем как текст, скан превращаем в картинки."""
    from pypdf import PdfReader
    r = PdfReader(io.BytesIO(data)); n = len(r.pages)
    pages = [(p.extract_text() or "").strip() for p in r.pages[:max_pages]]
    tail = f"\n(Показаны первые {max_pages} страниц из {n}.)" if n > max_pages else ""
    if all(len(p) > 40 for p in pages):
        return [{"type": "text", "text": "Документ пациента:\n" + "\n\n".join(pages) + tail}]
    import pypdfium2 as pdfium
    doc, parts = pdfium.PdfDocument(data), []
    for i in range(min(n, max_pages)):
        buf = io.BytesIO()
        doc[i].render(scale=2).to_pil().convert("RGB").save(buf, "JPEG", quality=88)
        parts.append(image_part(buf.getvalue()))
    if tail: parts.append({"type": "text", "text": tail.strip()})
    return parts

def report_pdf(text, bot_name, title="Заключение"):
    from fpdf import FPDF
    here = Path(__file__).parent / "assets"; text, title, bot_name = i18n.tr(text), i18n.tr(title), i18n.tr(bot_name)
    pdf = FPDF(); pdf.set_margins(18, 16); pdf.set_auto_page_break(True, 18); pdf.add_page()
    pdf.add_font("D", "", str(here / "DejaVuSans.ttf")); pdf.add_font("D", "B", str(here / "DejaVuSans-Bold.ttf"))
    pdf.set_font("D", "B", 16); pdf.set_text_color(12, 92, 99)
    pdf.multi_cell(0, 9, f"{title}: {bot_name}", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("D", "", 9); pdf.set_text_color(110)
    pdf.multi_cell(0, 6, diary.day(time.time(), "%d.%m.%Y") + "  |  " + i18n.tr("Подготовлено ИИ, не является медицинским документом"), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(3); pdf.set_text_color(25)
    clean = re.sub(r"[\U0001F000-\U0001FAFF\u2695\uFE0F]\s?", "", text)
    for line in clean.split("\n"):
        if not line.strip(): pdf.ln(3); continue
        for bit in [line]:
            head = re.fullmatch(r"\*\*(.+?)\*\*:?", bit.strip())
            pdf.set_font("D", "B" if head else "", 12 if head else 11)
            pdf.multi_cell(0, 6.2, head.group(1) if head else bit.replace("**", ""), new_x="LMARGIN", new_y="NEXT")
    return bytes(pdf.output())


def card_pdf(name, docs, bot_name):
    out = [f"Профиль: {name}", ""]
    for d in docs:
        m = d["meta"]; out += [f"**{m.get('date') or diary.day(d['ts'], '%d.%m.%Y')}: {m.get('title') or 'Запись'}**", m.get("summary") or "", ""]
        out += [f"• {x['name']}: {x['value']} {x['unit']}" + (f" (норма {x['ref']})" if x["ref"] else "") for x in m.get("measurements", [])] + [""]
    return report_pdf("\n".join(out) + "\n" + NOTE, bot_name, "Медицинская карта")

EXTRACT = """Извлеки из заключения данные для медкарты. Верни только JSON:
{"title": "короткое название", "date": "ДД.ММ.ГГГГ документа или пусто", "category": "labs|imaging|conclusion|prescription|visit|other",
"summary": "2-3 предложения", "attention": ["что требует внимания"],
"measurements": [{"name": "", "value": "", "unit": "", "ref": ""}], "meds": ["только назначенное врачом или уже принимаемое, с дозой как в источнике"]}
Числа, единицы и стороны переноси точно. Не добавляй ничего от себя. Предположения ИИ о препаратах в meds не включай. ФИО, адреса и номера не включай."""

def clean_meta(d):
    s = lambda v, n=300: str(v or "")[:n]
    L = lambda v: v if isinstance(v, list) else []
    return {"title": s(d.get("title"), 80), "date": s(d.get("date"), 10), "category": s(d.get("category"), 20), "summary": s(d.get("summary"), 900),
            "attention": [s(x) for x in L(d.get("attention"))[:8]], "meds": [s(x) for x in L(d.get("meds"))[:20]],
            "measurements": [{k: s(m.get(k), 80) for k in ("name", "value", "unit", "ref")} for m in L(d.get("measurements"))[:60] if isinstance(m, dict) and m.get("name")]}

def trends(docs):
    """Показатели по времени: имя, единица -> список (дата, значение)."""
    g = {}
    for d in sorted(docs, key=when):
        for m in d["meta"].get("measurements", []):
            g.setdefault((m["name"].strip().lower(), m["unit"].strip().lower()), {"m": m, "v": []})["v"].append((time.strftime("%d.%m.%y", time.localtime(when(d))), m["value"], m["ref"]))
    out = []
    for x in g.values():
        v = x["v"]; arrow = ""
        try:
            a, b = (float(re.sub(r"[^\d.]", "", q[1].replace(",", "."))) for q in v[-2:]); arrow = " 📈" if b > a else " 📉" if b < a else " ➡️"
        except ValueError: pass
        out.append(f"{x['m']['name']}, {x['m']['unit']}{arrow}\n" + " → ".join(f"{q[1]} ({q[0]})" for q in v[-5:]) + (f"\nнорма: {v[-1][2]}" if v[-1][2] else ""))
    return out

def when(d):
    try: return time.mktime(time.strptime(d["meta"].get("date", ""), "%d.%m.%Y"))
    except (ValueError, OverflowError): return d["ts"]


# --- снимки: найти на фото, вырезать, увеличить
LOCATE = """Ты размечаешь фото для врача. Верни только JSON:
{"kind": "scan|document|other", "what": "что за снимок, область, сторона", "regions": [{"name": "зона", "box": [x0, y0, x1, y1]}]}
scan: рентген, КТ, МРТ, УЗИ, ЭКГ, фото кожи или раны. document: бланк или текст. Координаты от 0 до 1000 от левого верхнего угла."""
FIND_SCAN = "Дай одну зону: сам снимок целиком, без рамки монитора, интерфейса, стола и подписей. Если снимков несколько, до 3 зон."
FIND_DETAIL = "Это уже вырезанный снимок. Дай 2-4 зоны для увеличения: где может быть находка и что важно для вопроса. Зоны бери с запасом, примерно от четверти до половины снимка. Диагноз не ставь."

def open_image(data):
    from PIL import Image, ImageOps
    im = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
    im.thumbnail((3000, 3000)); return im

def jpeg(im):
    b = io.BytesIO(); im.save(b, "JPEG", quality=92); return b.getvalue()

def part_image(part): return open_image(base64.b64decode(part["image_url"]["url"].split(",", 1)[1]))

def crop(im, box, pad=0.04, size=1800, bones=False):
    """Вырезка с запасом, увеличение и мягкий контраст. None, если координаты негодные."""
    from PIL import Image, ImageFilter, ImageOps
    try: x0, y0, x1, y1 = (min(1000.0, max(0.0, float(v))) / 1000 for v in box)
    except (TypeError, ValueError): return None
    if x1 - x0 < 0.03 or y1 - y0 < 0.03: return None
    w, h = im.size
    c = im.crop((int(max(0, x0 - pad) * w), int(max(0, y0 - pad) * h), int(min(1, x1 + pad) * w), int(min(1, y1 + pad) * h)))
    if min(c.size) < 24: return None
    k = min(4.0, size / max(c.size))
    if k > 1: c = c.resize((round(c.width * k), round(c.height * k)), Image.LANCZOS)
    if bones: c = ImageOps.autocontrast(ImageOps.grayscale(c), cutoff=0.5).filter(ImageFilter.UnsharpMask(60, 130, 0)).convert("RGB")
    return ImageOps.autocontrast(c, cutoff=0.5, preserve_tone=True).filter(ImageFilter.UnsharpMask(2, 60, 3))

def parse_regions(raw, limit):
    try: d = json.loads(raw)
    except ValueError: return "other", "", []
    if not isinstance(d, dict): return "other", "", []
    r = [(str(x.get("name") or "зона")[:80], x.get("box")) for x in d.get("regions") or [] if isinstance(x, dict) and isinstance(x.get("box"), list) and len(x["box"]) == 4]
    return str(d.get("kind")), str(d.get("what") or "")[:200], r[:limit]

def is_bones(what): return bool(re.search(r"рентген|\bкт\b|томограф|x-?ray|\bct\b", what.lower()))


# --- вторая проверка глубокой расшифровки
CHECK = """Ты второй врач. Перед тобой данные пациента и готовое заключение коллеги. Найди в нём ошибки, не переписывая его.
Сверь: каждую цифру, единицу, дату, сторону и норму с источником; не противоречат ли выводы данным; не пропущена ли опасная версия; верно ли указана срочность; нет ли препарата при названной аллергии, опасного сочетания, дозы рецептурного препарата; нет ли утверждений «болезни нет» по снимку.
Верни только JSON: {"urgent": "", "fixes": [{"old": "точный фрагмент из заключения", "new": "исправленный фрагмент", "why": "для пациента, одной фразой: что было написано неверно или неполно и как теперь правильно"}], "missed": ["важное, чего не хватает"]}
urgent заполняй, только если нужна помощь сейчас, а в заключении этого нет. Нет замечаний: пустые списки. Не придирайся к стилю и не выдумывай замечания. Не больше 3 правок и 2 пунктов missed, только самое важное."""

def apply_check(raw, answer):
    """Правки вставляем, только если фрагмент найден ровно один раз. Остальное пишем отдельной строкой."""
    d = json.loads(answer)
    if not isinstance(d, dict): raise ValueError
    s = lambda v: re.sub(r"\[\[.*?\]\]", "", str(v or "")).strip()[:600]
    fixed, extra = [], []
    for f in (d.get("fixes") or [])[:10]:
        if not isinstance(f, dict): continue
        old, new, why = str(f.get("old") or ""), s(f.get("new")), s(f.get("why"))
        if len(old) >= 4 and new and "[[" not in old and raw.count(old) == 1: raw = raw.replace(old, new); fixed.append(why or new)
        elif why or new: extra.append(why or new)
    extra += [x for x in map(s, (d.get("missed") or [])[:6]) if x]
    note = "\n\n**🔬 Вторая проверка**\n" + ("\n".join(["Исправлено:"] + [f"• {x}" for x in fixed]) + "\n" if fixed else "") + ("\n".join(["Обратите внимание:"] + [f"• {x}" for x in extra]) if extra else "")
    if not fixed and not extra: note += "Расхождений с вашими данными не нашлось."
    urgent = s(d.get("urgent"))
    return ("🚨 **" + urgent.replace("**", "") + "**\n\n" if urgent else "") + raw + note.rstrip()
