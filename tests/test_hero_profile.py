import unittest

from neyrobot_prod import hero_profile as hp


class HeroProfileTest(unittest.TestCase):
    def test_parse_and_prompt(self):
        hero = hp.parse('note {"clothing": "Russian police uniform, captain shoulder boards", '
                        '"role_hint": "police officer", "age": "30-35", "setting": "studio", "mood": "calm"}')
        self.assertEqual(hero["role_hint"], "police officer")
        self.assertIn("captain shoulder boards", hp.prompt_lines(hero))
        self.assertIn("Do not identify", hp.PROMPT)

    def test_parse_rejects_empty(self):
        with self.assertRaises(ValueError):
            hp.parse('{"clothing": ""}')
        with self.assertRaises(ValueError):
            hp.parse("nothing")
        self.assertIn("unknown", hp.prompt_lines({}))


if __name__ == "__main__":
    unittest.main()
