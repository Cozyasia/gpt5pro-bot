import json
import unittest

from neyrobot_prod import song_map as sm
from neyrobot_prod import treatment as tr
from tests.test_song_map import PAYLOAD

SONG = sm.build(PAYLOAD, 30)

RAW = json.dumps({
    "world": {"hero_ru": "офицер полиции", "hero": "police officer", "setting": "Russian city today",
              "attributes": ["Russian flag", "service cap", "eternal flame"], "message_ru": "о чести и долге"},
    "logline_ru": "Последняя ночь в городе перед расставанием.",
    "arc_ru": "От воспоминаний к принятию.",
    "locations": [
        {"name": "night street", "name_ru": "Ночная улица", "scene_ru": "Он идёт один под фонарями.",
         "look": "empty wet street, sodium lamps, night",
         "meaning": "loneliness", "sections": ["verse"]},
        {"name": "rooftop", "name_ru": "Крыша", "look": "rooftop over the city at night, city lights",
         "meaning": "the star above the city", "sections": ["chorus", "bogus"]},
        {"name": "", "look": "dropped"},
    ],
    "motifs": ["a paper star"], "light": {"verse": "cold blue", "chorus": "begin with warm gold then move through neutral daylight into a red sunset at the end", "x": "?"},
    "camera": {"low": "slow push-in", "high": "orbit"},
    "forbidden": ["roses"],
    "lines": [{"id": "L1", "section": "verse", "meaning": "walking alone", "emotion": "nostalgic"},
              {"id": "L3", "section": "chorus", "meaning": "she is his light", "emotion": "WEIRD"},
              {"id": "L99", "section": "verse"}],
})


class TreatmentTest(unittest.TestCase):
    def test_request_has_lines_rules_and_previous_ideas(self):
        req = tr.build_request(SONG, music_brief="поп", video_brief="ночной город", previous=["идея А"])
        self.assertIn("L3", req)
        self.assertIn("ты моя звезда", req)
        self.assertIn("SAME location", req)
        self.assertIn("идея А", req)
        self.assertIn("ночной город", req)

    def test_parse_validates_and_fills_every_line(self):
        t = tr.parse("prefix " + RAW, SONG)
        self.assertEqual([loc["name"] for loc in t["locations"]], ["night street", "rooftop"])
        self.assertEqual(t["locations"][1]["sections"], ["chorus"])
        self.assertEqual(set(t["lines"]), {ln.id for ln in SONG.lines})
        self.assertEqual(t["lines"]["L3"]["emotion"], "")
        self.assertEqual(t["lines"]["L1"]["emotion"], "nostalgic")
        self.assertNotIn("x", t["light"])
        self.assertLessEqual(len(t["light"]["chorus"].split()), 10)
        self.assertEqual(tr.labels(t), {"L1": "verse", "L3": "chorus"})

    def test_request_reads_full_song_and_photo(self):
        req = tr.build_request(SONG, music_brief="", video_brief="", full_lyrics="полный текст песни про честь",
                               hero={"clothing": "Russian police dress uniform", "role_hint": "police officer"})
        self.assertIn("полный текст песни про честь", req)
        self.assertIn("Russian police dress uniform", req)
        self.assertIn("none: you decide from the song and the photo", req)
        self.assertIn("SINGS to camera", req)
        t = tr.parse(RAW, SONG)
        self.assertEqual(t["world"]["attributes"][0], "Russian flag")
        msg = tr.message_html(t, SONG, variant=1)
        self.assertIn("офицер полиции", msg)
        self.assertIn("о чести и долге", msg)

    def test_request_demands_concrete_world_and_binds_user_idea(self):
        req = tr.build_request(SONG, music_brief="", video_brief="", user_idea="кабинет с флагом, аллея памяти")
        self.assertIn("CONCRETE, not abstract", req)
        self.assertIn("horizon", req)  # named as a forbidden abstract place
        self.assertIn("could fit almost any song", req)
        # the example must not hand the director one song's answer (it echoed a user's own idea on 23.12)
        self.assertNotIn("officer", req.lower())
        self.assertIn("USER'S OWN IDEA", req)
        self.assertIn("аллея памяти", req)
        self.assertNotIn("USER'S OWN IDEA", tr.build_request(SONG, music_brief="", video_brief=""))

    def test_parse_rejects_without_location_or_idea(self):
        with self.assertRaises(ValueError):
            tr.parse(json.dumps({"logline_ru": "x", "locations": []}), SONG)
        with self.assertRaises(ValueError):
            tr.parse(json.dumps({"locations": [{"name": "a", "look": "b"}]}), SONG)
        with self.assertRaises(ValueError):
            tr.parse("no json", SONG)

    def test_message_escapes_and_collapses_lyrics(self):
        t = tr.parse(RAW, SONG)
        t["logline_ru"] = "<b>атака</b>"
        msg = tr.message_html(t, SONG, variant=2)
        self.assertIn("&lt;b&gt;атака", msg)
        self.assertIn("<blockquote expandable>", msg)
        self.assertIn("ты моя звезда над городом", msg)
        self.assertIn("вариант 2", msg)
        self.assertIn("Ночная улица", msg)
        self.assertIn("(куплет)", msg)
        self.assertIn("Он идёт один под фонарями.", msg)
        self.assertIn("написать свою", msg)


if __name__ == "__main__":
    unittest.main()
