"""Дневник: разбор ввода, пороги, сводка, графики. Без Telegram и базы."""
import io, re
from datetime import datetime, timedelta, timezone
from pathlib import Path
import i18n

MSK = timezone(timedelta(hours=3))
KINDS = {"bp": ("❤️ Давление", "мм рт. ст."), "sugar": ("🩸 Сахар", "ммоль/л"), "temp": ("🌡 Температура", "°C"), "pain": ("😣 Боль", "из 10")}
ASK = {"bp": "Напишите или надиктуйте давление и, если есть, пульс. Например: 125/80 72",
       "sugar": "Напишите сахар в ммоль/л и когда мерили. Например: 5,6 натощак",
       "temp": "Напишите температуру. Например: 37,4",
       "pain": "Оцените боль от 0 до 10 и напишите где. Например: 6 поясница"}

def parse(kind, text):
    """-> (значения, заметка) или None. Невозможные числа не записываем."""
    found = list(re.finditer(r"\d+(?:[.,]\d+)?", text)); n = [float(x.group().replace(",", ".")) for x in found]
    use = {"bp": 3 if len(n) >= 3 else 2}.get(kind, 1)
    if len(n) < use: return None
    v = n[:use]
    if kind == "sugar":                        # в США и Таиланде меряют в мг/дл: 100 мг/дл это 5,6 ммоль/л
        mg = re.search(r"mg|мг", text.lower()); mmol = re.search(r"mmol|ммол", text.lower())
        if mg or (v[0] > 40 and not mmol): v[0] = round(v[0] / 18.016, 1)
        text = re.sub(r"(?i)(mg|мг|mmol|ммоль)\s*/\s*(dl|дл|l|л)", lambda m: " " * len(m[0]), text)
    if kind == "temp" and 86 <= v[0] <= 113: v[0] = round((v[0] - 32) / 1.8, 1)      # Фаренгейт
    ok = {"bp": lambda: 50 <= v[0] <= 300 and 20 <= v[1] <= 200 and v[1] < v[0] and (use == 2 or 20 <= v[2] <= 260),
          "sugar": lambda: 0.5 <= v[0] <= 50, "temp": lambda: 30 <= v[0] <= 44, "pain": lambda: 0 <= v[0] <= 10}[kind]()
    if not ok: return None
    note = re.sub(r"\s+", " ", text[found[use - 1].end():]).strip(" .,;:-/") or re.sub(r"\s+", " ", text[:found[0].start()]).strip(" .,;:-/")
    return v, note[:80]

def dot(s): return s if i18n.en() else s.replace(".", ",")
def show(kind, v):
    g = lambda x: dot(f"{x:g}")
    if kind == "bp": return f"{g(v[0])}/{g(v[1])}" + (f", пульс {g(v[2])}" if len(v) > 2 else "")
    return f"{g(v[0])} {KINDS[kind][1]}"

def alarm(kind, v):
    x = v[0]
    if kind == "bp":
        if x >= 180 or v[1] >= 120: return "🚨 Это очень высокое давление. Посидите спокойно 5 минут и измерьте снова. Если при этом боль в груди, одышка, слабость или онемение, нарушение речи или зрения, сразу звоните 103. Если симптомов нет, но давление держится, свяжитесь с врачом сегодня."
        if x < 90: return "⚠️ Давление низкое. Если кружится голова, темнеет в глазах, холодный пот или обморок, лягте и звоните 103."
        if len(v) > 2 and (v[2] > 130 or v[2] < 40): return "⚠️ Необычный пульс. Измерьте ещё раз в покое. Если плохо, есть боль в груди или обморок, звоните 103."
    if kind == "sugar":
        if x < 3.9: return "🚨 Сахар низкий. Если человек в сознании и может глотать, дайте сок или сладкий чай и измерьте снова через 15 минут. Если спутанность, судороги или потеря сознания, ничего не давайте в рот и звоните 103."
        if x >= 14: return "🚨 Сахар очень высокий. Свяжитесь с врачом сегодня. Если рвота, сильная жажда, частое дыхание, сонливость или спутанность, звоните 103."
    if kind == "temp":
        if x >= 38: 
            return ("🚨 Высокая температура. " if x >= 39.5 else "⚠️ ") + "Младенцу до 3 месяцев при 38 и выше нужна срочная помощь: 103. В любом возрасте звоните 103, если трудно дышать, скованность шеи, сыпь, судороги или спутанность."
        if x < 35: return "🚨 Температура слишком низкая. Измерьте ещё раз. Если подтвердилась, согрейте человека и звоните 103."
    if kind == "pain" and x >= 8: return "⚠️ Сильная боль. Если она внезапная, в груди, животе или голове, либо с температурой, рвотой или слабостью, звоните 103. Иначе покажитесь врачу сегодня."
    return ""

def day(ts, f="%d.%m.%y %H:%M"):
    if i18n.en(): f = re.sub(r"%d\.%m(\.%[yY])?", lambda m: "%d %b" + (" %Y" if m[1] else ""), f).replace(" в ", " at ")
    return datetime.fromtimestamp(ts, i18n.tz()).strftime(f)

def summary(rows):
    """Краткая сводка для ИИ и для меню: последнее, среднее, разброс."""
    out = []
    for k, (name, unit) in KINDS.items():
        r = [x for x in rows if x["k"] == k]
        if not r: continue
        a = [x["v"][0] for x in r]; g = lambda x: dot(f"{x:.1f}".rstrip("0").rstrip("."))
        mid = f"{g(sum(a)/len(a))}/{g(sum(x['v'][1] for x in r)/len(r))}" if k == "bp" else g(sum(a) / len(a))
        out.append(f"{name}: последнее {show(k, r[-1]['v'])} ({day(r[-1]['ts'])}), в среднем {mid}, от {g(min(a))} до {g(max(a))}, записей {len(r)}")
    return "\n".join(out)

def for_ai(rows):
    if not rows: return ""
    return "Дневник самонаблюдения (вводил сам человек):\n" + summary(rows) + "\nПоследние записи:\n" + "\n".join(f"{day(x['ts'])} {KINDS[x['k']][0][2:].strip()} {show(x['k'], x['v'])} {x['n']}" for x in rows[-25:])

# --- графики: рисуем в PDF, картинку получаем из него же
BLUE, ORANGE, INK, MUTED, GRID = (37, 125, 224), (244, 114, 48), (25, 25, 25), (102, 102, 102), (228, 228, 228)

def _panel(p, x, y, w, h, title, unit, series, refs=()):
    """series: [(имя, цвет, [(ts, значение)])]"""
    title, unit, series = i18n.tr(title), i18n.tr(unit), [(i18n.tr(a), b, c) for a, b, c in series]
    p.set_text_color(*INK); p.set_font("D", "B", 11); p.text(x, y + 4, title)
    p.set_text_color(*MUTED); p.set_font("D", "", 8); p.text(x + p.get_string_width(title) * 1.5 + 6, y + 4, unit)
    ys = [v for s in series for _, v in s[2]] + [r[0] for r in refs]; ts = [t for s in series for t, _ in s[2]]
    lo, hi = min(ys), max(ys); step = next(s for s in (0.5, 1, 2, 5, 10, 20, 50, 100) if (hi - lo) / s <= 4)
    lo, hi = (lo // step) * step, -(-hi // step) * step
    if hi - lo < 2 * step: lo, hi = lo - step, hi + step
    L, R, T, D = x + 11, x + w - 34, y + 10, y + h - 7
    Y = lambda v: D - (v - lo) / (hi - lo) * (D - T); t0, t1 = min(ts), max(ts)
    X = lambda t: (L + R) / 2 if t0 == t1 else L + 2 + (t - t0) / (t1 - t0) * (R - L - 4)
    p.set_line_width(0.15); v = lo
    while v <= hi + 1e-9:
        p.set_draw_color(*GRID); p.line(L, Y(v), R, Y(v)); s = dot(f"{v:g}"); p.text(L - 2 - p.get_string_width(s), Y(v) + 1, s); v += step
    for r, label in refs:
        p.set_draw_color(*MUTED); p.set_dash_pattern(1, 1); p.line(L, Y(r), R, Y(r)); p.set_dash_pattern(); p.text(R + 2, Y(r) + 1, label)
    marks = [t0, t1] if t1 - t0 >= 86400 else [t0]
    if t1 - t0 >= 4 * 86400: marks.insert(1, (t0 + t1) / 2)
    for t in marks:
        s = day(t, "%d.%m"); p.text(min(max(L, X(t) - p.get_string_width(s) / 2), R - p.get_string_width(s)), D + 5, s)
    for name, col, pts in series:
        p.set_draw_color(*col); p.set_line_width(0.6)
        for a, b in zip(pts, pts[1:]): p.line(X(a[0]), Y(a[1]), X(b[0]), Y(b[1]))
        for t, val in pts:
            p.set_fill_color(255, 255, 255); p.ellipse(X(t) - 1.5, Y(val) - 1.5, 3, 3, "F"); p.set_fill_color(*col); p.ellipse(X(t) - 1.1, Y(val) - 1.1, 2.2, 2.2, "F")
        lab = dot(f"{name} {pts[-1][1]:g}").strip(); yy = Y(pts[-1][1]) + 1
        for r, _ in refs:
            if abs(yy - 1 - Y(r)) < 4: yy = Y(r) + (5 if pts[-1][1] <= r else -3)
        p.set_text_color(*INK); p.set_font("D", "B", 8); p.text(X(pts[-1][0]) + 3 if t0 != t1 else X(t0) + 3, yy, lab); p.set_font("D", "", 8); p.set_text_color(*MUTED)

def panels(kind, rows):
    r = sorted((x for x in rows if x["k"] == kind), key=lambda x: x["ts"])[-60:]; col = lambda i: [(x["ts"], x["v"][i]) for x in r if len(x["v"]) > i]
    if not r: return []
    name, unit = KINDS[kind]; name = name.split(" ", 1)[1]
    if kind == "bp":
        out = [(name, unit, [("верхнее", BLUE, col(0)), ("нижнее", ORANGE, col(1))], [(135, "135"), (85, "85")])]
        return out + ([("Пульс", "уд/мин", [("", BLUE, col(2))], [])] if col(2) else [])
    return [(name, unit, [("", BLUE, col(0))], [(37, "37")] if kind == "temp" else [])]

def _pdf(fmt="A4"):
    from fpdf import FPDF
    here = Path(__file__).parent / "assets"; p = FPDF(format=fmt); p.set_auto_page_break(False)
    p.add_font("D", "", str(here / "DejaVuSans.ttf")); p.add_font("D", "B", str(here / "DejaVuSans-Bold.ttf")); return p

def chart_png(kind, rows):
    import pypdfium2 as pdfium
    ps = panels(kind, rows)
    if not ps: return None
    H = 72; p = _pdf((170, 10 + H * len(ps) + 6)); p.add_page()
    for i, a in enumerate(ps): _panel(p, 6, 6 + H * i, 158, H - 6, *a)
    if kind == "bp": p.set_font("D", "", 7); p.set_text_color(*MUTED); p.text(6, p.h - 3, i18n.tr("Пунктир: домашнее давление от 135/85 принято считать повышенным. Ваша цель может быть другой."))
    b = io.BytesIO(); pdfium.PdfDocument(bytes(p.output()))[0].render(scale=2.6).to_pil().convert("RGB").save(b, "PNG"); return b.getvalue()

def pdf(rows, bot_name):
    p = _pdf(); p.add_page(); y = 14
    p.set_font("D", "B", 15); p.set_text_color(12, 92, 99); p.text(16, y, i18n.tr(f"Дневник самочувствия: {bot_name}")); y += 6
    p.set_font("D", "", 8); p.set_text_color(*MUTED); p.text(16, y, i18n.tr(f"{day(rows[0]['ts'], '%d.%m.%Y')} - {day(rows[-1]['ts'], '%d.%m.%Y')}. Данные внёс сам человек. Пунктир: 135/85 для домашнего давления, 37 для температуры.")); y += 6
    for k in KINDS:
        for a in panels(k, rows):
            if y + 62 > 285: p.add_page(); y = 14
            _panel(p, 16, y, 178, 58, *a); y += 64
    p.add_page(); y = 16; p.set_text_color(*INK); p.set_font("D", "B", 11); p.text(16, y, i18n.tr("Записи")); y += 7; p.set_font("D", "", 9)
    for x in reversed(rows[-200:]):
        if y > 285: p.add_page(); y = 16
        p.text(16, y, day(x["ts"])); p.text(48, y, i18n.tr(KINDS[x["k"]][0].split(" ", 1)[1])); p.text(80, y, i18n.tr(show(x["k"], x["v"]))); p.text(128, y, re.sub(r"[^\w\s.,:;()/+-]", "", x["n"])[:38]); y += 5.4
    return bytes(p.output())
