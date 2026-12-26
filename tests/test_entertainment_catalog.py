from __future__ import annotations

import inspect
from pathlib import Path
import unittest

from neyrobot_prod.entertainment.catalog import (
    entertainment_menu_v2_enabled,
    get_menu,
    iter_menus,
)
from neyrobot_prod.entertainment.keyboards import build_keyboard, classify_callback


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class FakeButton:
    def __init__(self, text, callback_data):
        self.text = text
        self.callback_data = callback_data


class FakeMarkup:
    def __init__(self, rows):
        self.inline_keyboard = rows


class EntertainmentFlagTests(unittest.TestCase):
    def test_flag_accepts_user_id_for_owner_canary(self):
        self.assertIn(
            "user_id",
            inspect.signature(entertainment_menu_v2_enabled).parameters,
        )

    def test_default_is_disabled(self):
        self.assertFalse(entertainment_menu_v2_enabled({}))

    def test_render_activates_menu_when_flag_is_missing(self):
        self.assertTrue(entertainment_menu_v2_enabled({"RENDER_GIT_COMMIT": "abc123"}, user_id=42))
        self.assertFalse(entertainment_menu_v2_enabled({"RENDER_GIT_COMMIT": "abc123", "ENTERTAINMENT_MENU_V2": "0"}, user_id=42))

    def test_truthy_and_falsey_values(self):
        for value in ("", "0", "false", "no", "off", "FALSE", " Off "):
            with self.subTest(value=value):
                self.assertFalse(
                    entertainment_menu_v2_enabled({"ENTERTAINMENT_MENU_V2": value})
                )

        for value in ("1", "true", "yes", "on", "TRUE", " On "):
            with self.subTest(value=value):
                self.assertTrue(
                    entertainment_menu_v2_enabled({"ENTERTAINMENT_MENU_V2": value})
                )

    def test_owner_canary_enables_only_the_configured_owner(self):
        environ = {
            "ENTERTAINMENT_MENU_V2": "0",
            "ENTERTAINMENT_MENU_V2_OWNER_CANARY": "1",
            "OWNER_ID": "4242",
        }
        self.assertTrue(entertainment_menu_v2_enabled(environ, user_id=4242))
        self.assertFalse(entertainment_menu_v2_enabled(environ, user_id=7))
        self.assertFalse(entertainment_menu_v2_enabled(environ))

    def test_owner_canary_fails_closed_for_invalid_configuration(self):
        for owner_id in ("", "0", "not-a-number"):
            with self.subTest(owner_id=owner_id):
                self.assertFalse(
                    entertainment_menu_v2_enabled(
                        {
                            "ENTERTAINMENT_MENU_V2": "0",
                            "ENTERTAINMENT_MENU_V2_OWNER_CANARY": "1",
                            "OWNER_ID": owner_id,
                        },
                        user_id=4242,
                    )
                )

    def test_global_flag_still_enables_every_user(self):
        environ = {
            "ENTERTAINMENT_MENU_V2": "1",
            "ENTERTAINMENT_MENU_V2_OWNER_CANARY": "0",
            "OWNER_ID": "4242",
        }
        self.assertTrue(entertainment_menu_v2_enabled(environ, user_id=7))


class EntertainmentRolloutConfigTests(unittest.TestCase):
    def test_checked_in_rollout_defaults_are_fail_closed(self):
        sample = (PROJECT_ROOT / "env.sample").read_text(encoding="utf-8")
        self.assertIn("ENTERTAINMENT_MENU_V2=0", sample)
        self.assertIn("ENTERTAINMENT_MENU_V2_OWNER_CANARY=0", sample)

        blueprint = (PROJECT_ROOT / "render.yaml").read_text(encoding="utf-8")
        self.assertRegex(
            blueprint,
            r"(?m)^  - key: ENTERTAINMENT_MENU_V2\n    value: '0'$",
        )
        self.assertRegex(
            blueprint,
            r"(?m)^  - key: ENTERTAINMENT_MENU_V2_OWNER_CANARY\n    value: '0'$",
        )


class EntertainmentCatalogTests(unittest.TestCase):
    @staticmethod
    def _texts(menu_id):
        return [[button.text for button in row] for row in get_menu(menu_id).rows]

    @staticmethod
    def _callbacks(menu_id):
        return [
            button.callback_data
            for row in get_menu(menu_id).rows
            for button in row
        ]

    def test_root_menu_matches_approved_layout(self):
        self.assertEqual(
            self._texts("root"),
            [
                ["🎬 Нейро Продакшен"],
                ["⭐ Селфи со звездой"],
                ["🔥 В тренде", "🎥 Создать видео"],
                ["📸 Фото и эффекты", "🎵 Музыка и песня"],
                ["🎮 Игры с AI", "🎉 Чем заняться"],
                ["📝 Свой запрос"],
                ["⬅️ Назад"],
            ],
        )
        self.assertEqual(
            self._callbacks("root"),
            [
                "ent:menu:production",
                "fun:aiselfie",
                "ent:menu:trends",
                "ent:menu:video",
                "ent:menu:photo",
                "fun:music",
                "fun:quiz",
                "fun:ideas",
                "fun:free",
                "mode:root",
            ],
        )

    def test_star_selfie_is_reachable_from_root_trends_and_photo(self):
        for menu_id in ("root", "trends", "photo"):
            matches = [
                button for row in get_menu(menu_id).rows for button in row
                if button.callback_data == "fun:aiselfie"
            ]
            self.assertEqual(1, len(matches), menu_id)
            self.assertEqual("⭐ Селфи со звездой", matches[0].text)

    def test_phase_one_active_routes_reuse_existing_fun_callbacks(self):
        expected = {
            "production": {"fun:video_director"},
            "trends": {
                "fun:revive", "fun:avatar", "fun:aiselfie", "fun:reels",
                "fun:photo_dance", "fun:in_movie", "fun:video_greeting", "fun:video_faceswap",
            },
            "video": {
                "fun:textvideo",
                "fun:revive",
                "fun:reels",
                "fun:film",
                "fun:storyboard",
                "fun:video_director",
                "fun:video_montage",
                "fun:vocalclip",
                "fun:continue_video",
            },
            "photo": {
                "fun:img",
                "fun:aiselfie",
                "fun:faceswap",
                "fun:removebg",
                "fun:replacebg",
                "fun:retouch",
                "fun:remove_object",
                "fun:outpaint",
                "fun:vision",
                "fun:outfit",
            },
        }
        for menu_id, callbacks in expected.items():
            with self.subTest(menu_id=menu_id):
                self.assertTrue(callbacks.issubset(set(self._callbacks(menu_id))))

    def test_photo_editing_routes_are_live_not_coming_soon(self):
        photo = get_menu("photo")
        by_callback = {
            button.callback_data: button
            for row in photo.rows
            for button in row
        }
        expected = {
            "fun:retouch": "✨ Ретушь / убрать лишнее",
            "fun:remove_object": "🧽 Удалить объект или текст",
            "fun:outpaint": "↔️ Расширить кадр",
            "fun:vision": "👁 Что на фото?",
        }
        self.assertEqual(set(expected), set(expected) & set(by_callback))
        for callback, label in expected.items():
            with self.subTest(callback=callback):
                self.assertEqual(label, by_callback[callback].text)
                self.assertEqual("active", by_callback[callback].status)

    def test_trend_templates_reuse_real_media_workflows(self):
        trends = get_menu("trends")
        by_callback = {
            button.callback_data: button
            for row in trends.rows
            for button in row
        }
        expected = {
            "fun:photo_dance": "💃 Фото танцует",
            "fun:in_movie": "🎞 Я в кино",
            "fun:video_greeting": "🎁 Видео-поздравление",
            "fun:hero_replace": "🎬 Замена героя в видео",
            "fun:video_faceswap": "🎭 Быстрая замена лица",
        }
        self.assertEqual(set(expected), set(expected) & set(by_callback))
        for callback, label in expected.items():
            with self.subTest(callback=callback):
                self.assertEqual(label, by_callback[callback].text)
                self.assertEqual("active", by_callback[callback].status)

    def test_remaining_soon_items_are_replaced_by_real_workflow_routes(self):
        expected = {
            "production": {"fun:video_translation"},
            "trends": {"fun:before_after", "fun:outfit"},
            "video": {"fun:continue_video"},
            "photo": {"fun:outfit"},
        }
        for menu_id, callbacks in expected.items():
            with self.subTest(menu_id=menu_id):
                buttons = {
                    button.callback_data: button
                    for row in get_menu(menu_id).rows
                    for button in row
                }
                self.assertTrue(callbacks.issubset(buttons))
                for callback in callbacks:
                    self.assertEqual("active", buttons[callback].status)

    def test_vocal_clip_is_reachable_from_create_video(self):
        matches = [
            button for row in get_menu("video").rows for button in row
            if button.callback_data == "fun:vocalclip"
        ]
        self.assertEqual(1, len(matches))
        self.assertIn("вокалом", matches[0].text.lower())

    def test_production_presets_use_existing_director(self):
        production = get_menu("production")
        self.assertEqual(production.rows[0][0].callback_data, "revideo:start")
        self.assertEqual(production.rows[0][0].text, "🏡 AI-видеообзор недвижимости")
        active = [button for row in production.rows for button in row
                  if button.callback_data.startswith("ent:brief:")]
        self.assertEqual(len(active), 8)
        self.assertTrue(all(button.status == "active" for button in active))
        self.assertTrue(any("услуг" in button.text.lower() for button in active))
        self.assertTrue(any("UGC" in button.text for button in active))

    def test_catalog_integrity(self):
        menus = iter_menus()
        self.assertEqual(len(menus), len({menu.menu_id for menu in menus}))
        self.assertEqual(
            {menu.menu_id for menu in menus},
            {"root", "production", "trends", "video", "photo", "replacement"},
        )

        all_labels = []
        for menu in menus:
            labels = [button.text for row in menu.rows for button in row]
            self.assertEqual(len(labels), len(set(labels)), menu.menu_id)
            all_labels.extend(labels)
            for row in menu.rows:
                self.assertIn(len(row), (1, 2), menu.menu_id)
                for button in row:
                    self.assertLessEqual(len(button.callback_data.encode("utf-8")), 64)
                    if button.status == "soon":
                        self.assertIn("· Скоро", button.text)
                        self.assertTrue(button.callback_data.startswith("ent:soon:"))

        joined = "\n".join(all_labels)
        for forbidden in ("Автостудия", "Создать видео по идее", "Фото поёт"):
            self.assertNotIn(forbidden, joined)
        self.assertEqual(
            1,
            sum("Видео по тексту или голосу" in label for label in all_labels),
        )

    def test_replacement_selector_preserves_existing_workflows(self):
        self.assertIn("ent:menu:replacement", self._callbacks("trends"))
        self.assertEqual(self._callbacks("replacement"), [
            "fun:video_faceswap", "fun:hero_replace", "ent:back:trends",
        ])
        self.assertEqual(classify_callback("ent:menu:replacement").target, "replacement")
        self.assertEqual(classify_callback("ent:back:trends").kind, "back")
        self.assertIn("мерцание", get_menu("replacement").intro)

    def test_unknown_menu_is_rejected(self):
        with self.assertRaises(KeyError):
            get_menu("missing")


class EntertainmentKeyboardTests(unittest.TestCase):
    def test_renderer_preserves_rows_text_and_callbacks(self):
        markup = build_keyboard("root", FakeButton, FakeMarkup)
        rendered = [
            [(button.text, button.callback_data) for button in row]
            for row in markup.inline_keyboard
        ]
        expected = [
            [(button.text, button.callback_data) for button in row]
            for row in get_menu("root").rows
        ]
        self.assertEqual(expected, rendered)


class EntertainmentCallbackTests(unittest.TestCase):
    def test_known_callbacks_are_classified(self):
        cases = {
            "ent:menu:video": ("menu", "video"),
            "ent:soon:ugc_ad": ("soon", "ugc_ad"),
            "ent:back:root": ("back", "root"),
        }
        for value, expected in cases.items():
            with self.subTest(value=value):
                route = classify_callback(value)
                self.assertEqual(expected, (route.kind, route.target))

    def test_malformed_or_unknown_callbacks_are_safe(self):
        values = (
            "",
            "fun:revive",
            "ent:menu:",
            "ent:menu:missing",
            "ent:menu:video:extra",
            "ent:back:missing",
            "ent:soon:",
            "ent:soon:UGC",
            "ent:soon:bad-id",
            "ent:soon:" + "a" * 41,
        )
        for value in values:
            with self.subTest(value=value):
                route = classify_callback(value)
                self.assertEqual(("unknown", ""), (route.kind, route.target))


if __name__ == "__main__":
    unittest.main()
