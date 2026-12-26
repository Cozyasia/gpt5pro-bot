import pytest
from neyrobot_prod.voice_catalog import OPENAI_VOICES
from neyrobot_prod.voice_preview_cache import prepare_previews

def test_budget_and_cache(tmp_path):
    calls = []
    def synth(voice, text, instructions):
        calls.append(voice.voice_id)
        return b"ID3test"
    voices = OPENAI_VOICES[:3]
    assert prepare_previews(voices, "text", "style", tmp_path, synth) == {}
    assert calls == []
    first = prepare_previews(voices, "text", "style", tmp_path, synth, max_requests=2)
    assert len(first) == len(calls) == 2
    second = prepare_previews(voices, "text", "style", tmp_path, synth)
    assert second == first
    assert len(calls) == 2
    third = prepare_previews(voices, "text", "style", tmp_path, synth, max_requests=1)
    assert len(third) == len(calls) == 3

def test_invalid_audio_is_not_cached(tmp_path):
    with pytest.raises(ValueError):
        prepare_previews(OPENAI_VOICES[:1], "text", "style", tmp_path,
                         lambda *args: b"error", max_requests=1)
    assert list(tmp_path.iterdir()) == []

@pytest.mark.parametrize("budget", [-1, 14, 1.5])
def test_invalid_budget(tmp_path, budget):
    with pytest.raises(ValueError):
        prepare_previews(OPENAI_VOICES, "text", "style", tmp_path,
                         lambda *args: pytest.fail("unexpected request"), max_requests=budget)
