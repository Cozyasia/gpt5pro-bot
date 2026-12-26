import unittest

from neyrobot_prod import music_mood as mm


class ParseTest(unittest.TestCase):
    def test_model_json_is_parsed_and_defaults_fill_gaps(self):
        profile = mm.parse_response('Here: {"emotion":"Sad","energy":"low","expression":"teary eyes"} done')
        self.assertEqual((profile.emotion, profile.energy, profile.smile), ("sad", "low", "never"))
        self.assertEqual(profile.expression, "teary eyes")
        self.assertEqual(profile.label_ru, "грусть")

    def test_unknown_emotion_is_rejected(self):
        with self.assertRaises(ValueError):
            mm.parse_response('{"emotion":"angry-ish"}')

    def test_round_trip_through_manifest_dict(self):
        profile = mm.parse_response('{"emotion":"playful","energy":"high","smile":"frequent"}')
        self.assertEqual(mm.profile_from_dict(profile.to_dict()), profile)


class RulesTest(unittest.TestCase):
    def test_sad_song_forbids_smile_playful_allows_it(self):
        sad = mm.profile_from_dict({"emotion": "sad"})
        fun = mm.profile_from_dict({"emotion": "playful"})
        self.assertIn("no smiling", mm.avatar_lines(sad))
        self.assertIn("smiling and playful", mm.avatar_lines(fun))
        self.assertNotIn("no smiling", mm.avatar_lines(fun))

    def test_scene_lines_include_camera(self):
        profile = mm.profile_from_dict({"emotion": "dramatic", "camera": "slow push-in"})
        self.assertIn("CAMERA: slow push-in", mm.scene_lines(profile))


class FallbackTest(unittest.TestCase):
    def test_keyword_fallback(self):
        self.assertEqual(mm.keyword_profile("я помню войну и потери", "").emotion, "sad")
        self.assertEqual(mm.keyword_profile("", "весёлый праздничный клип").emotion, "joyful")
        self.assertEqual(mm.keyword_profile("", "").emotion, "neutral")

    def test_request_contains_lyrics_and_schema(self):
        text = mm.build_request("строчка песни", "клип про офицера")
        self.assertIn("строчка песни", text)
        self.assertIn('"emotion"', text)


if __name__ == "__main__":
    unittest.main()
