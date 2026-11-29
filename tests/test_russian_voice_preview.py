from unittest.mock import Mock
import pytest
from neyrobot_prod.russian_voice_preview import prepare_russian_preview

@pytest.mark.parametrize("provider", ["elevenlabs", "yandex"])
def test_preview_cache(tmp_path, provider):
    client = Mock()
    client.post.return_value.content = b"ID3sample"
    assert not prepare_russian_preview(tmp_path, client, provider, "voice", "key")
    client.post.assert_not_called()
    first = prepare_russian_preview(tmp_path, client, provider, "voice", "key", max_requests=1)
    assert first["voice"].read_bytes() == b"ID3sample"
    assert prepare_russian_preview(tmp_path, client, provider, "voice", "") == first
    client.post.assert_called_once()

def test_invalid_budget(tmp_path):
    client = Mock()
    with pytest.raises(ValueError):
        prepare_russian_preview(tmp_path, client, "yandex", "voice", "key", max_requests=2)
    client.post.assert_not_called()
