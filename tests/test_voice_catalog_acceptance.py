from neyrobot_prod import voice_catalog as catalog


def test_comparison_pool_has_ten_slots_each_without_publishing_candidates():
    voices = getattr(catalog, "CATALOG_VOICES", ())
    assert len(voices) == 20
    assert sum(v.gender == "male" for v in voices) == 10
    assert sum(v.gender == "female" for v in voices) == 10
    assert len({v.voice_id for v in voices}) == 20
    assert all(v.provider == "comet" and v.model == "eleven_v4" and v.language == "ru" for v in voices)
    assert "Ella" not in {v.voice_id for v in voices}
    assert {v.voice_id for v in catalog.published_voices()} == {"James", "Bernard", "Mark", "Clint", "Chad", "Elias", "Elliot", "Martin", "Noah", "Vincent", "Maya", "Mabel", "Leslie", "Eleanor", "Sandra", "Kylie", "Lara", "Marlene", "Miriam"}


def test_selection_does_not_leak_qa_candidates():
    from neyrobot_prod.voice_selection import VoiceSelection
    selection = VoiceSelection()
    assert {selection.next_voice("male").voice_id for _ in range(10)} == {"James", "Bernard", "Mark", "Clint", "Chad", "Elias", "Elliot", "Martin", "Noah", "Vincent"}
    assert selection.next_voice("male") is None
    assert {selection.next_voice("female").voice_id for _ in range(9)} == {"Maya", "Mabel", "Leslie", "Eleanor", "Sandra", "Kylie", "Lara", "Marlene", "Miriam"}
    assert selection.next_voice("female") is None
