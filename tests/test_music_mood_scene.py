import unittest
from types import SimpleNamespace

from neyrobot_prod import music_mood as mm


class MoodForSceneTest(unittest.TestCase):
    def test_scene_emotion_overrides_clip_emotion(self):
        clip = mm.profile_from_dict({"emotion": "sad", "energy": "low", "smile": "never", "expression": "tears"})
        joyful = SimpleNamespace(action="SHOT 2 | TYPE: performance | ACTION: x | MOOD: joyful, warm gold | CUTAWAY: y")
        scene = mm.for_scene(clip, joyful)
        self.assertEqual((scene.emotion, scene.smile, scene.energy), ("joyful", mm._SMILE_DEFAULT["joyful"], "low"))
        self.assertIn("joyful", mm.avatar_lines(scene))

    def test_without_scene_mood_clip_mood_stays(self):
        clip = mm.profile_from_dict({"emotion": "sad", "energy": "low", "smile": "never"})
        self.assertIs(mm.for_scene(clip, SimpleNamespace(action="SHOT 1 | ACTION: x")), clip)
        self.assertIs(mm.for_scene(clip, SimpleNamespace(action="SHOT 1 | MOOD: weird | CUTAWAY: y")), clip)
        self.assertIs(mm.for_scene(clip, None), clip)


if __name__ == "__main__":
    unittest.main()
