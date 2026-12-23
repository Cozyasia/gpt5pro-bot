# -*- coding: utf-8 -*-
"""Weather answers from MET Norway Locationforecast 2.0 (free, commercial use
allowed with attribution and an identifying User-Agent).

Flow: detect a weather question -> one short LLM call extracts city,
coordinates, IANA time zone and days -> one HTTP request to api.met.no
(cached 30 min per point) -> plain-text answer with attribution.
Any failure returns None so the caller falls back to live web search.
"""
from __future__ import annotations

import json
import re
import time
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from typing import Awaitable, Callable
from zoneinfo import ZoneInfo

API_URL = "https://api.met.no/weatherapi/locationforecast/2.0/compact"
CACHE_SECONDS = 30 * 60
MAX_DAYS = 7
_CACHE: dict[tuple[float, float], tuple[float, dict]] = {}

_WEATHER_RE = re.compile(
    r"\b(?:погод(?:а|е|у|ы|ой)\b|температур\w*\s+(?:на\s+улице|завтра|сегодня|в\s)|"
    r"будет\s+(?:ли\s+)?(?:дожд|снег|жарко|холодно|тепло)\w*|какая\s+(?:сейчас\s+)?на\s+улице)",
    re.I,
)

_MONTHS = ("января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа",
           "сентября", "октября", "ноября", "декабря")

_SYMBOLS = (
    ("thunder", "гроза"),
    ("heavysnow", "сильный снег"), ("lightsnow", "небольшой снег"), ("snow", "снег"),
    ("heavysleet", "сильный мокрый снег"), ("lightsleet", "небольшой мокрый снег"), ("sleet", "мокрый снег"),
    ("heavyrain", "сильный дождь"), ("lightrain", "небольшой дождь"), ("rain", "дождь"),
    ("fog", "туман"), ("partlycloudy", "переменная облачность"), ("cloudy", "облачно"),
    ("fair", "малооблачно"), ("clearsky", "ясно"),
)


def is_weather_query(text: str) -> bool:
    return bool(_WEATHER_RE.search(text or ""))


def symbol_ru(code: str) -> str:
    base = (code or "").split("_")[0]
    for key, label in _SYMBOLS:
        if key in base:
            return label
    return ""


def _parse_json(text: str) -> dict | None:
    match = re.search(r"\{.*\}", text or "", re.S)
    if not match:
        return None
    try:
        data = json.loads(match.group(0))
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def extraction_prompt(question: str, today: date) -> str:
    return (
        "Определи по вопросу о погоде город и дни. Ответь ТОЛЬКО JSON без пояснений:\n"
        '{"city": "город в именительном падеже по-русски или null", "lat": число, "lon": число, '
        '"tz": "часовой пояс IANA, например Europe/Moscow", "days": [смещения дней от сегодня, 0..6]}\n'
        "Сегодня = 0, завтра = 1, послезавтра = 2; «на выходные» — ближайшие суббота и воскресенье; "
        "«на неделю» — 0..6; если день не назван — [0, 1]. Если город не назван — city: null.\n"
        f"Сегодня {today.isoformat()} ({today.strftime('%A')}).\n"
        f"Вопрос: {question}"
    )


def parse_place(raw: str) -> dict | None:
    data = _parse_json(raw)
    if not data:
        return None
    city = data.get("city")
    if not city:
        return {"city": None}
    try:
        lat, lon = float(data["lat"]), float(data["lon"])
        tz = ZoneInfo(str(data.get("tz") or "Europe/Moscow"))
    except Exception:
        return None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    days = sorted({int(d) for d in (data.get("days") or [0, 1]) if str(d).lstrip("-").isdigit() and 0 <= int(d) < 10})
    return {"city": str(city).strip(), "lat": lat, "lon": lon, "tz": tz, "days": days[:MAX_DAYS] or [0, 1]}


def summarize_days(payload: dict, tz: ZoneInfo, wanted: list[date]) -> dict[date, dict]:
    series = sorted(
        ((datetime.fromisoformat(item["time"].replace("Z", "+00:00")), item.get("data") or {})
         for item in ((payload.get("properties") or {}).get("timeseries") or [])),
        key=lambda pair: pair[0],
    )
    days: dict[date, dict] = {d: {"temps": [], "wind": [], "precip": 0.0, "symbols": Counter(), "day_symbols": Counter()} for d in wanted}
    covered_until = datetime.min.replace(tzinfo=timezone.utc)
    for moment, data in series:
        local = moment.astimezone(tz)
        bucket = days.get(local.date())
        details = (data.get("instant") or {}).get("details") or {}
        period = None
        if data.get("next_1_hours"):
            period, hours = data["next_1_hours"], 1
        elif data.get("next_6_hours") and moment >= covered_until:
            period, hours = data["next_6_hours"], 6
        if period is not None:
            covered_until = moment + timedelta(hours=hours)
        if bucket is None:
            continue
        if "air_temperature" in details:
            bucket["temps"].append(float(details["air_temperature"]))
        if "wind_speed" in details:
            bucket["wind"].append(float(details["wind_speed"]))
        if period is not None:
            bucket["precip"] += float(((period.get("details") or {}).get("precipitation_amount")) or 0.0)
            label = symbol_ru((period.get("summary") or {}).get("symbol_code", ""))
            if label:
                bucket["symbols"][label] += hours
                if 8 <= local.hour <= 20:
                    bucket["day_symbols"][label] += hours
    out: dict[date, dict] = {}
    for d, b in days.items():
        if not b["temps"]:
            continue
        common = (b["day_symbols"] or b["symbols"]).most_common(1)
        out[d] = {
            "tmin": min(b["temps"]), "tmax": max(b["temps"]),
            "wind": max(b["wind"]) if b["wind"] else None,
            "precip": round(b["precip"], 1),
            "sky": common[0][0] if common else "",
        }
    return out


def _deg(value: float) -> str:
    n = round(value)
    return f"−{abs(n)}" if n < 0 else f"+{n}" if n > 0 else "0"


def _day_name(d: date, today: date) -> str:
    label = {0: "Сегодня", 1: "Завтра", 2: "Послезавтра"}.get((d - today).days)
    stamp = f"{d.day} {_MONTHS[d.month - 1]}"
    return f"{label}, {stamp}" if label else stamp


def format_answer(city: str, summary: dict[date, dict], today: date) -> str:
    lines = [f"🌤 Погода: {city}"]
    for d in sorted(summary):
        s = summary[d]
        temp = _deg(s["tmin"]) if round(s["tmin"]) == round(s["tmax"]) else f"{_deg(s['tmin'])}…{_deg(s['tmax'])}"
        bits = [f"{temp} °C"]
        if s["sky"]:
            bits.append(s["sky"])
        if s["precip"] >= 0.1:
            bits.append(f"осадки {s['precip']:g} мм".replace(".", ","))
        if s["wind"] is not None:
            bits.append(f"ветер до {round(s['wind'])} м/с")
        lines.append(f"• {_day_name(d, today)}: " + ", ".join(bits))
    lines.append("Данные: MET Norway (yr.no), CC BY 4.0")
    return "\n".join(lines)


async def fetch_forecast(lat: float, lon: float, user_agent: str, *, client_factory=None) -> dict:
    key = (round(lat, 2), round(lon, 2))
    cached = _CACHE.get(key)
    if cached and cached[0] > time.time():
        return cached[1]
    if client_factory is None:
        import httpx
        client_factory = lambda: httpx.AsyncClient(timeout=10)  # noqa: E731
    async with client_factory() as client:
        response = await client.get(API_URL, params={"lat": f"{key[0]:.2f}", "lon": f"{key[1]:.2f}"},
                                    headers={"User-Agent": user_agent})
    response.raise_for_status()
    payload = response.json()
    _CACHE[key] = (time.time() + CACHE_SECONDS, payload)
    return payload


def user_agent(public_url: str) -> str:
    contact = (public_url or "").strip() or "https://t.me/neyronixbot"
    return f"NEYRONIX-bot/1.0 (+{contact})"


AskFn = Callable[[str], Awaitable[str]]


async def answer(question: str, ask: AskFn, *, public_url: str = "", now: datetime | None = None,
                 client_factory=None) -> str | None:
    """Weather reply, a request for the city, or None to fall back to web search."""
    try:
        moscow_today = (now or datetime.now(timezone.utc)).astimezone(ZoneInfo("Europe/Moscow")).date()
        place = parse_place(await ask(extraction_prompt(question, moscow_today)))
        if place is None:
            return None
        if not place["city"]:
            return "🌤 Для какого города нужен прогноз? Напишите, например: «погода в Казани завтра»."
        tz = place["tz"]
        local_today = (now or datetime.now(timezone.utc)).astimezone(tz).date()
        wanted = [local_today + timedelta(days=d) for d in place["days"]]
        payload = await fetch_forecast(place["lat"], place["lon"], user_agent(public_url), client_factory=client_factory)
        summary = summarize_days(payload, tz, wanted)
        if not summary:
            return None
        return format_answer(place["city"], summary, local_today)
    except Exception:
        return None
