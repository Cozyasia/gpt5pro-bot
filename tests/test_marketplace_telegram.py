import unittest
from neyrobot_prod.marketplace_studio import ProductProject, Stage, Output, Marketplace, add_references
from neyrobot_prod.marketplace_telegram import apply_action, buttons, load, prompt, save

class MarketplaceTelegramTests(unittest.TestCase):
    def test_intake_and_save(self):
        p = apply_action(ProductProject(), 'output:complete')
        p = apply_action(p, 'market:ozon')
        self.assertEqual(p.stage, Stage.REFERENCES)
        data = {}
        save(data, p)
        self.assertEqual(load(data), p)
        self.assertIn(('Продолжить', 'mp:continue'), buttons(p))
        outputs = buttons(ProductProject())
        self.assertNotIn(('Видео-реклама с AI-аватаром', 'mp:output:video'), outputs)
        self.assertEqual(
            apply_action(ProductProject(), 'output:video').output.value,
            'video',
        )
    def test_brief_questions_allow_skip_and_previous(self):
        from neyrobot_prod.marketplace_studio import set_brief_answer

        project = ProductProject(stage=Stage.BRIEF)
        with self.assertRaisesRegex(ValueError, "Первый вопрос"):
            apply_action(project, "brief:skip")
        project = set_brief_answer(project, "Парфюм")
        project = apply_action(project, "brief:skip")
        self.assertEqual(project.brief_step, 2)
        project = apply_action(project, "brief:previous")
        self.assertEqual(project.brief_step, 1)
        project = set_brief_answer(project, "Стеклянный флакон, 10 мл")
        project = apply_action(project, "brief:skip")
        project = apply_action(project, "brief:skip")
        self.assertEqual(project.stage, Stage.REVIEW)
        self.assertIn("Парфюм", project.brief)
        self.assertIn("10 мл", project.brief)

    def test_reference_instructions_explain_paperclip_and_extra_photo_button(self):
        project = ProductProject(
            output=Output.PHOTOS,
            marketplace=Marketplace.OZON,
            stage=Stage.REFERENCES,
        )
        self.assertIn("нажмите на скрепку 📎", prompt(project))
        self.assertIn(("📎 Как загрузить фото", "mp:more"), buttons(project))
        project = add_references(project, ("photo-1",))
        self.assertIn("нажмите на скрепку 📎", prompt(project))
        self.assertIn(("📎 Добавить ещё фото", "mp:more"), buttons(project))

    def test_preview_available_only_after_confirmation(self):
        from neyrobot_prod.marketplace_studio import set_brief, confirm_attributes
        from neyrobot_prod.marketplace_telegram import buttons
        p = ProductProject(stage=Stage.BRIEF, reference_ids=('ref',))
        p = confirm_attributes(set_brief(p, 'Фарфоровая кружка'))
        self.assertIn(('Проверить задание', 'mp:preview'), buttons(p))
        self.assertEqual(apply_action(p, 'preview'), p)
        with self.assertRaises(ValueError):
            apply_action(ProductProject(), 'preview')

    def test_unavailable_generation_cannot_finish(self):
        from neyrobot_prod.marketplace_studio import set_brief, confirm_attributes
        p = ProductProject(stage=Stage.BRIEF, reference_ids=('ref',))
        p = confirm_attributes(set_brief(p, 'Кружка'))
        with self.assertRaisesRegex(ValueError, 'Создать за указанную стоимость'):
            apply_action(p, 'finish')

    def test_back(self):
        p = apply_action(ProductProject(), 'output:photos')
        self.assertEqual(apply_action(p, 'back').stage, Stage.OUTPUT)

if __name__ == '__main__':
    unittest.main()
