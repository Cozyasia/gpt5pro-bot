"""Напоминание о визите: понять дату и время из обычной фразы. Время из часового пояса человека."""
import re
from datetime import datetime, timedelta
import i18n

MON = ("январ", "феврал", "март", "апрел", "ма", "июн", "июл", "август", "сентябр", "октябр", "ноябр", "декабр")
GEN = ("января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября", "ноября", "декабря")
WD = ("понедельник", "вторник", "сред", "четверг", "пятниц", "суббот", "воскресен")
WS = ("пн", "вт", "ср", "чт", "пт", "сб", "вс")

EN_MON = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
EN_WD = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
def parse_en(text, now):
    """January 15 at 10:30 am cardiologist; tomorrow at 9; next Friday 3 pm."""
    t = " " + text.lower() + " "; cut = []; d = None; explicit = False
    def find(p):
        m = re.search(p, t)
        if m: cut.append(m.span())
        return m
    M = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
    try:
        if m := find(r"\b(?:the )?(day after tomorrow|tomorrow|today|tonight)\b"): d = (now + timedelta(days={"today": 0, "tonight": 0, "tomorrow": 1}.get(m[1], 2))).date()
        elif m := find(r"\b(?:on )?(\d{4})-(\d{1,2})-(\d{1,2})\b"): d = datetime(int(m[1]), int(m[2]), int(m[3])).date(); explicit = True
        elif m := find(r"\b(?:on )?(?:the )?(\d{1,2})(?:st|nd|rd|th)?(?: of)? " + M + r"(?:,? (\d{4}))?\b"): d = datetime(int(m[3] or now.year), EN_MON.index(m[2]) + 1, int(m[1])).date(); explicit = bool(m[3])
        elif m := find(r"\b(?:on )?" + M + r" (?:the )?(\d{1,2})(?:st|nd|rd|th)?\b(?!:)(?:,? (\d{4}))?"): d = datetime(int(m[3] or now.year), EN_MON.index(m[1]) + 1, int(m[2])).date(); explicit = bool(m[3])
        elif m := find(r"\b(?:on )?(?:next |this )?(mon|tue|wed|thu|fri|sat|sun)(?:day|s|sday|nesday|rs|rsday|urday)?\b"): d = (now + timedelta(days=(EN_WD.index(m[1]) - now.weekday()) % 7 or 7)).date()
    except ValueError: return None
    if not d: return None
    for a, b in cut: t = t[:a] + "|" * (b - a) + t[b:]
    h = mi = None
    if m := (find(r"\b(?:at )?(\d{1,2})[:.](\d{2})\s*([ap])?\.?(?:m\b\.?)?") or find(r"\b(?:at )?(\d{1,2})()\s*([ap])\.?m\b\.?") or find(r"\bat (\d{1,2})()()\b")):
        h, mi = int(m[1]), int(m[2] or 0)
        if m[3] and not 1 <= h <= 12: return None
        if m[3] == "p" and h < 12: h += 12
        if m[3] == "a" and h == 12: h = 0
        if h > 23 or mi > 59: return None
    elif m := find(r"\b(?:at )?(noon|midday)\b"): h, mi = 12, 0
    return _finish(text, cut, d, h, mi, explicit, now, r"(?i)\b(remind me( about| of)?|appointment|visit|to see|with|my|an?|the|about)\b", "doctor's visit")

def parse(text, now):
    """-> (datetime, известно_ли_время, к кому) или None. now: datetime с MSK."""
    if i18n.en() and (r := parse_en(text, now)): return r
    t = " " + text.lower().replace("ё", "е") + " "; cut = []
    def find(p):
        m = re.search(p, t)
        if m: cut.append(m.span())
        return m
    explicit = False; d = None
    if m := find(r"\b(послезавтра|завтра|сегодня)\b"): d = (now + timedelta(days={"сегодня": 0, "завтра": 1, "послезавтра": 2}[m[1]])).date()
    elif m := find(r"\b(\d{1,2})[./](\d{1,2})(?:[./](\d{4}|\d{2}))?\b(?!\s*(?:час|утра|вечера|дня))"):
        y = int(m[3]) + (2000 if len(m[3]) == 2 else 0) if m[3] else now.year; explicit = bool(m[3])
        try: d = datetime(y, int(m[2]), int(m[1])).date()
        except ValueError: return None
    elif m := find(r"\b(\d{1,2})(?:-?го)?\s+(январ|феврал|март|апрел|ма(?=[йя])|июн|июл|август|сентябр|октябр|ноябр|декабр)[а-я]*(?:\s+(\d{4})(?:\s*г(?:ода|\.)?)?)?"):
        explicit = bool(m[3])
        try: d = datetime(int(m[3] or now.year), MON.index(m[2]) + 1, int(m[1])).date()
        except ValueError: return None
    elif m := find(r"\b(?:в|во)\s+(?:следующ\w+\s+)?(понедельник|вторник|сред|четверг|пятниц|суббот|воскресен)\w*"):
        d = (now + timedelta(days=(WD.index(m[1]) - now.weekday()) % 7 or 7)).date()
    if not d: return None
    for a, b in cut: t = t[:a] + "|" * (b - a) + t[b:]
    h = mi = None
    if m := (find(r"\b(?:в\s+)?(\d{1,2})[:.\-](\d{2})\b") or find(r"\b(?:в|к)\s+(\d{1,2})()\s*(?:час\w*|ч\b)?(?=\s|\||[,.])")):
        h, mi = int(m[1]), int(m[2] or 0); part = re.match(r"\s*(утра|дня|вечера)", t[m.end():])
        if part:
            cut.append((m.end(), m.end() + part.end()))
            if part[1] in ("дня", "вечера") and h < 12: h += 12
        if h > 23 or mi > 59: return None
    return _finish(text, cut, d, h, mi, explicit, now, r"(?i)\b(напомни(те)?|запис\w*|при[её]м|визит|у меня|мне|о|про)\b", "приём у врача")

def _finish(text, cut, d, h, mi, explicit, now, noise, empty):
    known = h is not None
    w = datetime(d.year, d.month, d.day, h if known else 9, mi or 0, tzinfo=now.tzinfo)
    if w < now - timedelta(days=1) and not explicit and w.date() < now.date():
        try: w = w.replace(year=w.year + 1)
        except ValueError: return None
    if (known and w <= now) or w.date() < now.date() or w > now + timedelta(days=730): return None
    s = " " + text + " "
    for a, b in sorted(cut, reverse=True): s = s[:a] + " " + s[b:]
    who = re.sub(r"\s+", " ", re.sub(noise, " ", s)).strip(" ,.;:-")
    return w, known, who[:80] or empty

def label(w, known):
    if i18n.en(): return f"{w:%B} {w.day}, {w:%a}" + (f", {w:%H:%M}" if known else "")
    return f"{w.day} {GEN[w.month - 1]}, {WS[w.weekday()]}" + (f", {w:%H:%M}" if known else "")

def when(w, known, now):
    """Когда напоминать: накануне в 19:00 и за 2 часа (без времени: утром в 8:00)."""
    eve = (w - timedelta(days=1)).replace(hour=19, minute=0); near = w - timedelta(hours=2) if known else w.replace(hour=8, minute=0)
    out = [x for x in (eve, near) if x > now + timedelta(minutes=1)]
    if not out and known and w - timedelta(minutes=20) > now: out = [w - timedelta(minutes=20)]
    return out
