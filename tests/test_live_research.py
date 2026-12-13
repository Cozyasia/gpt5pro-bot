import unittest
from unittest.mock import patch
from app.services import live_research as research

class LiveResearchTests(unittest.TestCase):
    def test_detect_and_extract(self):
        prompt="Ты бизнес-редактор NEYRONIX.\n\nИсходные данные пользователя:\nСделай анализ криминальных новостей за сегодня в Москве"
        payload={"prompt":prompt}
        self.assertTrue(research.needs_search(payload))
        self.assertEqual(research.user_query(payload),"Сделай анализ криминальных новостей за сегодня в Москве")
        self.assertFalse(research.needs_search({"prompt":"Подготовь письмо клиенту сегодня"}))
        self.assertTrue(research.needs_search({"prompt":"Найди актуальные источники","work_workflow":"research"}))
    def test_reject_unverified_owner_before_search(self):
        with patch.object(research,"has_owner_unlimited",return_value=False),patch.object(research,"relay") as relay:
            with self.assertRaises(PermissionError):
                research.verify_search_quote(None,1,"token",{"prompt":"Новости за сегодня"})
            relay.assert_not_called()
    def test_actual_sources_and_no_template(self):
        sources="[1] Example news\nДата публикации/обновления: 2026-12-13\nURL: https://example.com/news\nФрагмент: Факт"
        payload={"prompt":"Ты редактор. Составь черновик","user_prompt":"Новости за сегодня"}
        with patch.object(research,"has_owner_unlimited",return_value=True),patch.object(research,"telegram_identity",return_value=777),patch.object(research,"relay",return_value={"sources":sources}) as relay,patch.dict("os.environ",{"BOT_TOKEN":"test"}):
            provider,context=research.prepare_research(None,1,payload)
            self.assertEqual(relay.call_args.args[1],{"telegram_user_id":777,"query":"Новости за сегодня"})
            self.assertIn(sources,provider["prompt"])
            self.assertNotIn("Ты редактор",provider["prompt"])
            self.assertIn("https://example.com/news",research.append_sources("Ответ [1]",context))
        with self.assertRaises(ValueError):
            research.append_sources("Ответ","Нет источников")
if __name__=="__main__":
    unittest.main()
