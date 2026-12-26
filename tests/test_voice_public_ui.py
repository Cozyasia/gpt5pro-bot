from neyrobot_prod.voice_public_ui import available, sample_path, preferences, menu
from neyrobot_prod.voice_catalog import published_voices

def test_cache_only(tmp_path):
    assert not available(tmp_path)
    voice = published_voices()[0]
    sample_path(voice, tmp_path).write_bytes(b"sample")
    assert available(tmp_path) == (voice,)
    text, keyboard = menu(1, voice.gender, root=tmp_path)
    assert voice.label in text
    assert keyboard.inline_keyboard[0][0].callback_data == "vstudio:play:" + voice.voice_id

def test_preferences_isolated(tmp_path):
    assert preferences(1, root=tmp_path) == (None, set())
    preferences(1, "choose", "James", tmp_path)
    preferences(1, "favorite", "James", tmp_path)
    assert preferences(1, root=tmp_path) == ("James", {"James"})
    assert preferences(2, root=tmp_path) == (None, set())
    preferences(1, "remove", "James", tmp_path)
    assert preferences(1, root=tmp_path) == ("James", set())
