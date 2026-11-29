from unittest.mock import Mock
import pytest
from neyrobot_prod.voice_preview_batch import prepare_openai_batch

def test_batch_budget_and_reuse(tmp_path):
    client = Mock()
    response = client.post.return_value
    response.headers = {"content-type": "audio/mpeg"}
    response.content = b"ID3sample"
    args = (tmp_path, client, "https://example.test/v1", "test-key")
    assert prepare_openai_batch(*args) == {}
    client.post.assert_not_called()
    result = prepare_openai_batch(*args, max_requests=2)
    assert len(result) == 2
    assert client.post.call_count == 2
    for call in client.post.call_args_list:
        assert call.args[0] == "https://example.test/v1/audio/speech"
        assert call.kwargs["json"]["model"] == "gpt-4o-mini-tts"
        assert call.kwargs["json"]["instructions"]
    assert prepare_openai_batch(*args) == result
    assert client.post.call_count == 2

def test_non_audio_response_rejected(tmp_path):
    client = Mock()
    client.post.return_value.headers = {"content-type": "application/json"}
    with pytest.raises(ValueError):
        prepare_openai_batch(tmp_path, client, "https://example.test/v1", "test-key", max_requests=1)
    assert not list(tmp_path.iterdir())

def test_insecure_endpoint_rejected(tmp_path):
    client = Mock()
    with pytest.raises(ValueError):
        prepare_openai_batch(tmp_path, client, "http://example.test", "test-key", max_requests=1)
    client.post.assert_not_called()
