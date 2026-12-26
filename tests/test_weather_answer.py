# -*- coding: utf-8 -*-
"""MET Norway weather answers, offline: fake LLM and fake HTTP client."""
from __future__ import annotations

import asyncio
import json
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from neyrobot_prod import weather_answer as wx

NOW = datetime(2026, 12, 23, 19, 40, tzinfo=timezone.utc)  # 22:40 Moscow


def met_payload(start: datetime, hours: int = 72) -> dict:
    series = []
    for h in range(hours):
        t = start + timedelta(hours=h)
        series.append({
            "time": t.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "data": {
                "instant": {"details": {"air_temperature": -10 + (h % 24) / 4, "wind_speed": 3 + (h % 5)}},
                "next_1_hours": {"summary": {"symbol_code": "lightsnow_day" if 6 <= h % 24 <= 17 else "cloudy"},
                                 "details": {"precipitation_amount": 0.1}},
            },
        })
    # six-hourly tail, as MET returns after the hourly part
    t = start + timedelta(hours=hours)
    for _ in range(8):
        series.append({"time": t.strftime("%Y-%m-%dT%H:%M:%SZ"), "data": {
            "instant": {"details": {"air_temperature": -2.0, "wind_speed": 9.0}},
            "next_6_hours": {"summary": {"symbol_code": "rain"}, "details": {"precipitation_amount": 3.0}}}})
        t += timedelta(hours=6)
    return {"properties": {"timeseries": series}}


class FakeResponse:
    def __init__(self, payload): self.payload = payload
    def raise_for_status(self): pass
    def json(self): return self.payload


class FakeClient:
    calls: list = []
    def __init__(self, payload, fail=False): self.payload, self.fail = payload, fail
    async def __aenter__(self): return self
    async def __aexit__(self, *a): return False
    async def get(self, url, params=None, headers=None):
        FakeClient.calls.append((url, params, headers))
        if self.fail:
            raise RuntimeError("network down")
        return FakeResponse(self.payload)


def ask_returning(obj):
    async def ask(prompt):
        ask.prompt = prompt
        return "Ответ:\n" + json.dumps(obj, ensure_ascii=False)
    return ask


class WeatherAnswerTests(unittest.TestCase):
    def setUp(self):
        wx._CACHE.clear()
        FakeClient.calls = []

    def run_answer(self, place, payload=None, fail=False, question="Какая завтра погода в Москве?"):
        payload = payload or met_payload(datetime(2026, 12, 23, 21, tzinfo=timezone.utc))
        return asyncio.run(wx.answer(question, ask_returning(place), public_url="https://bot.example",
                                     now=NOW, client_factory=lambda: FakeClient(payload, fail)))

    def test_detects_weather_questions_only(self):
        for q in ("Какая завтра погода в Москве?", "прогноз погоды в Сочи", "будет ли дождь завтра",
                  "Температура на улице сейчас", "что с погодой на выходных"):
            self.assertTrue(wx.is_weather_query(q), q)
        for q in ("Погодите минутку", "купить зонтик", "какая температура плавления меди", "Чем полезна гречка?"):
            self.assertFalse(wx.is_weather_query(q), q)

    def test_symbol_labels(self):
        self.assertEqual(wx.symbol_ru("lightsnowshowers_night"), "небольшой снег")
        self.assertEqual(wx.symbol_ru("heavyrainandthunder"), "гроза")
        self.assertEqual(wx.symbol_ru("partlycloudy_day"), "переменная облачность")
        self.assertEqual(wx.symbol_ru("clearsky_polartwilight"), "ясно")

    def test_tomorrow_answer_has_numbers_and_attribution(self):
        text = self.run_answer({"city": "Москва", "lat": 55.7558, "lon": 37.6173, "tz": "Europe/Moscow", "days": [1]})
        self.assertIn("🌤 Погода: Москва", text)
        self.assertIn("Завтра, 24 декабря:", text)
        self.assertRegex(text, r"−\d+…−?\+?\d+ °C|−\d+ °C")
        self.assertIn("небольшой снег", text)
        self.assertIn("осадки 2,4 мм", text)
        self.assertIn("ветер до 7 м/с", text)
        self.assertIn("MET Norway", text)
        url, params, headers = FakeClient.calls[0]
        self.assertEqual(url, wx.API_URL)
        self.assertEqual(params, {"lat": "55.76", "lon": "37.62"})
        self.assertEqual(headers["User-Agent"], "NEYRONIX-bot/1.0 (+https://bot.example)")

    def test_six_hourly_tail_is_not_double_counted(self):
        tz = ZoneInfo("UTC")
        start = datetime(2026, 12, 23, 0, tzinfo=timezone.utc)
        out = wx.summarize_days(met_payload(start, hours=24), tz, [datetime(2026, 12, 24).date()])
        day = out[datetime(2026, 12, 24).date()]
        self.assertEqual(day["precip"], 12.0)  # four 6-hour periods of 3 mm
        self.assertEqual(day["sky"], "дождь")

    def test_missing_city_asks_for_it(self):
        text = self.run_answer({"city": None})
        self.assertIn("Для какого города", text)
        self.assertEqual(FakeClient.calls, [])

    def test_failures_fall_back_to_search(self):
        self.assertIsNone(self.run_answer({"city": "Москва", "lat": 55.75, "lon": 37.62, "tz": "Europe/Moscow"}, fail=True))
        self.assertIsNone(self.run_answer({"city": "Москва", "lat": 999, "lon": 37.62}))
        self.assertIsNone(asyncio.run(wx.answer("погода в Москве", lambda p: asyncio.sleep(0, "не json"), now=NOW)))
        self.assertIsNone(self.run_answer({"city": "Москва", "lat": 55.75, "lon": 37.62, "tz": "Europe/Moscow", "days": [8]},
                                          payload=met_payload(datetime(2026, 12, 23, tzinfo=timezone.utc), hours=24)))

    def test_cache_avoids_a_second_request(self):
        place = {"city": "Москва", "lat": 55.75, "lon": 37.62, "tz": "Europe/Moscow", "days": [0]}
        self.run_answer(place)
        self.run_answer(place)
        self.assertEqual(len(FakeClient.calls), 1)

    def test_live_search_tries_weather_first(self):
        main = (Path(__file__).resolve().parents[1] / "main.py").read_text(encoding="utf-8")
        body = main[main.index("async def maybe_handle_live_query("):]
        body = body[:body.index("\nasync def ", 10)]
        self.assertLess(body.index("_wx.is_weather_query(original_text)"), body.index("_crypto_contextual_text("))
        self.assertIn("public_url=PUBLIC_URL", body)


if __name__ == "__main__":
    unittest.main()
