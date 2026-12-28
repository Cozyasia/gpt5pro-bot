"""Язык и часовой пояс человека. Логика и тексты бота русские, на выходе их переводит словарь en.txt."""
import re
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from pathlib import Path
import geo

LANG = ContextVar("lang", default="ru")
ZONE = ContextVar("zone", default=180)                  # минуты от UTC
COUNTRY = ContextVar("country", default="")
LANGS = {"ru": "🇷🇺 Русский", "en": "🇬🇧 English"}
CY = "А-Яа-яЁё"; _cy = re.compile(f"[{CY}]")

def enter(u):
    """Настройки человека на время обработки одного сообщения."""
    lang = u.get("lang") or "ru"; LANG.set(lang); COUNTRY.set(u.get("country") or ""); ZONE.set(zone(u))
def zone(u):
    """Выбранный пояс в минутах, иначе пояс страны, иначе Москва для русского и UTC для английского."""
    return u["tz"] if u.get("tz") is not None else geo.C[u["country"]][3] if u.get("country") in geo.C else 180 if (u.get("lang") or "ru") == "ru" else 0
def en(): return LANG.get() == "en"
def tz(z=None):
    z = ZONE.get() if z is None else z; return ZoneInfo(z) if isinstance(z, str) else timezone(timedelta(minutes=z))
def zone_label(z=None):
    raw = ZONE.get() if z is None else z; z = int(datetime.now(tz(raw)).utcoffset().total_seconds() // 60); h, m = divmod(abs(z), 60); s = f"UTC{'-' if z < 0 else '+'}{h}" + (f":{m:02d}" if m else "")
    return "Москва, " + s if (raw == "Europe/Moscow" or raw == 180 and COUNTRY.get() in ("", "ru")) and not en() else s
def sos(country=None): return geo.number(COUNTRY.get() if country is None else country).replace(" или ", " or ") or "your local emergency number (112 in the EU, 911 in the US)"

def load(path):
    out = []
    for line in Path(path).read_text("utf-8").split("\n"):
        if " => " not in line or line.startswith("#"): continue
        a, b = line.split(" => ", 1); lit = [x for x in a.split("{}")]
        rx = r"([^\n]+?)".join(re.escape(x) for x in lit)
        if a.endswith("{}"): rx = rx[:-len(r"([^\n]+?)")] + r"([^\n]*)"
        n = iter(range(1, 20)); rep = re.sub(r"\{\}", lambda m: f"\0{next(n)}\0", b)
        out.append((len(a.replace("{}", "")), max(lit, key=len), re.compile(f"(?<![{CY}]){rx}(?![{CY}])"), rep))
    return [x[1:] for x in sorted(out, key=lambda x: -x[0])]
RULES = load(Path(__file__).parent / "en.txt")

def tr(text, lang=None, country=None, rules=None):
    if (lang or LANG.get()) != "en" or not text or not _cy.search(text): return text
    for key, rx, rep in rules or RULES:
        if key in text: text = rx.sub(lambda m: re.sub("\0(\\d)\0", lambda g: m.group(int(g[1])), rep), text)
    return text.replace("§", sos(country))

def back(text):
    """Нажатая английская кнопка меню -> русская, которую знает логика."""
    return _back.get(text, text)
_back = {}
def menu(labels): _back.update({tr(x, "en"): x for x in labels})

AI = """

LANGUAGE. The person reads English. This overrides any instruction above about writing in Russian or translating into Russian: write the whole answer in English and translate the headings of your plan. Keep the service markers in double square brackets exactly as they are written above, in Russian letters. Translate documents written in any other language into English. The person may live in any country: do not assume Russia, do not mention Russian insurance or clinics, use international names of medicines. In an emergency tell them to call {sos}. Give lab values with the units printed in the document."""
def ai(): return AI.replace("{sos}", sos()) if en() else ""
JSON = "\n\nWrite all text values for the person in English. Keep the JSON keys and codes unchanged."
def ai_json(): return JSON if en() else ""
