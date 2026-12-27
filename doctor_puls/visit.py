"""Напоминание о визите: понять дату и время из обычной фразы. Время московское."""
import re
from datetime import datetime, timedelta
from diary import MSK

MON = ("январ", "феврал", "март", "апрел", "ма", "июн", "июл", "август", "сентябр", "октябр", "ноябр", "декабр")
GEN = ("января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября", "ноября", "декабря")
WD = ("понедельник", "вторник", "сред", "четверг", "пятниц", "суббот", "воскресен")
WS = ("пн", "вт", "ср", "чт", "пт", "сб", "вс")

def parse(text, now):
    """-> (datetime, известно_ли_время, к кому) или None. now: datetime с MSK."""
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
    known = h is not None
    w = datetime(d.year, d.month, d.day, h if known else 9, mi or 0, tzinfo=MSK)
    if w < now - timedelta(days=1) and not explicit and w.date() < now.date():
        try: w = w.replace(year=w.year + 1)
        except ValueError: return None
    if (known and w <= now) or w.date() < now.date() or w > now + timedelta(days=730): return None
    s = " " + text + " "
    for a, b in sorted(cut, reverse=True): s = s[:a] + " " + s[b:]
    who = re.sub(r"\s+", " ", re.sub(r"(?i)\b(напомни(те)?|запис\w*|при[её]м|визит|у меня|мне|о|про)\b", " ", s)).strip(" ,.;:-")
    return w, known, who[:80] or "приём у врача"

def label(w, known): return f"{w.day} {GEN[w.month - 1]}, {WS[w.weekday()]}" + (f", {w:%H:%M}" if known else "")

def when(w, known, now):
    """Когда напоминать: накануне в 19:00 и за 2 часа (без времени: утром в 8:00)."""
    eve = (w - timedelta(days=1)).replace(hour=19, minute=0); near = w - timedelta(hours=2) if known else w.replace(hour=8, minute=0)
    out = [x for x in (eve, near) if x > now + timedelta(minutes=1)]
    if not out and known and w - timedelta(minutes=20) > now: out = [w - timedelta(minutes=20)]
    return out
