import json
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo
from app.services.research_scope import daily_scope,render_daily

class ResearchScopeTests(unittest.TestCase):
    def test_strict_scope(self):
        scope=daily_scope("Криминальные новости за сегодня в Москве",datetime(2026,12,13,22,24,tzinfo=ZoneInfo("Europe/Moscow")))
        self.assertEqual(scope["date"],"2026-12-13")
        self.assertTrue(scope["moscow_city"])
        self.assertTrue(scope["crime_only"])
        evidence="13 декабря 2026 года в Москве возбуждено уголовное дело о мошенничестве."
        sources=f"[1] Example\nДата публикации/обновления: 2026-12-13\nURL: https://example.com/one\nФрагмент: {evidence}\n\n[2] Old\nURL: https://example.com/old\nФрагмент: 11 декабря 2026 года в Риме задержали подозреваемого."
        event={"event_date":scope["date"],"location":"Москва","category":"crime","title":"Расследование мошенничества","description":"Сообщается о возбуждении уголовного дела.","source_ids":[1],"evidence":evidence}
        result=render_daily(json.dumps({"events":[event,{**event,"title":"Старое событие","event_date":"2026-12-11"},{**event,"title":"Рим","location":"Рим"},{**event,"title":"Пожар","category":"other"},{**event,"title":"Вымышленная цитата","evidence":"Такого текста в источнике нет"},{**event,"title":"Чужой источник","source_ids":[99]},{**event,"title":"Неверная дата","evidence":"11 декабря 2026 года в Риме задержали подозреваемого.","source_ids":[2]}]},ensure_ascii=False),sources,scope)
        self.assertIn("Расследование мошенничества",result)
        self.assertIn("https://example.com/one",result)
        for banned in ("Старое событие","Рим","Пожар","Вымышленная цитата","Чужой источник","Неверная дата","https://example.com/old"):
            self.assertNotIn(banned,result)
        self.assertIn("не удалось выделить",render_daily('{"events":[]}',sources,scope))
        with self.assertRaises(ValueError):
            render_daily("Обычный текст без структуры",sources,scope)
    def test_yesterday_and_unrelated(self):
        now=datetime(2026,12,13,10,tzinfo=ZoneInfo("Europe/Moscow"))
        self.assertEqual(daily_scope("Новости вчера",now)["date"],"2026-12-12")
        self.assertIsNone(daily_scope("Письмо клиенту сегодня",now))
