from dataclasses import replace
from neyrobot_prod.voice_catalog import OPENAI_VOICES, STYLES, preview_key, published_voices

def test_candidates_are_unique_and_russian_first():
    assert len(OPENAI_VOICES) == 13
    assert len({v.voice_id for v in OPENAI_VOICES}) == 13
    assert all(v.language == "ru" for v in OPENAI_VOICES)
    assert len(STYLES) == 5

def test_publication_requires_approval():
    assert {v.voice_id for v in published_voices()} == {"Maya", "James", "Bernard", "Mark", "Clint", "Chad", "Elias", "Elliot", "Martin", "Noah", "Vincent", "Mabel", "Leslie", "Eleanor", "Sandra", "Kylie", "Lara", "Marlene", "Miriam"}
    assert published_voices(OPENAI_VOICES) == ()
    approved = replace(OPENAI_VOICES[0], approved=True)
    assert published_voices((approved, OPENAI_VOICES[1])) == (approved,)

def test_preview_cache_is_deterministic_and_separates_inputs():
    v = OPENAI_VOICES[0]
    key = preview_key(v, "Привет", "natural")
    assert key == preview_key(v, "Привет", "natural")
    assert len(key) == 64
    for other in (replace(v, provider="other"), replace(v, model="other"),
                  replace(v, language="en"), OPENAI_VOICES[1]):
        assert key != preview_key(other, "Привет", "natural")
    assert key != preview_key(v, "Пока", "natural")
    assert key != preview_key(v, "Привет", "business")
