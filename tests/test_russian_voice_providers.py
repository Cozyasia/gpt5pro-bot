from unittest.mock import Mock
import pytest
from neyrobot_prod.russian_voice_providers import elevenlabs_speech, yandex_speech

def client_with_audio(audio=b"ID3sample"):
    client = Mock()
    client.post.return_value.content = audio
    return client

def test_eleven_russian():
    client = client_with_audio()
    assert elevenlabs_speech(client, "test-key", "voice", "Привет") == b"ID3sample"
    kwargs = client.post.call_args.kwargs
    assert kwargs["json"]["language_code"] == "ru"
    assert kwargs["json"]["model_id"] == "eleven_multilingual_v2"
    assert kwargs["headers"]["xi-api-key"] == "test-key"

def test_yandex_russian():
    client = client_with_audio()
    assert yandex_speech(client, "test-key", "alena", "Привет") == b"ID3sample"
    assert client.post.call_args.kwargs["data"]["lang"] == "ru-RU"

@pytest.mark.parametrize("provider", [elevenlabs_speech, yandex_speech])
def test_missing_key(provider):
    client = client_with_audio()
    with pytest.raises(ValueError):
        provider(client, "", "voice", "Привет")
    client.post.assert_not_called()

@pytest.mark.parametrize("provider", [elevenlabs_speech, yandex_speech])
def test_invalid_audio(provider):
    client = client_with_audio(b'{"error":"bad"}')
    with pytest.raises(ValueError):
        provider(client, "test-key", "voice", "Привет")
    client.post.assert_called_once()


from neyrobot_prod.russian_voice_providers import comet_eleven_submit, comet_eleven_status

def test_comet_submit():
    client = Mock()
    client.post.return_value.json.return_value = {"id": "task-1"}
    assert comet_eleven_submit(client, "key", "voice", "Привет") == "task-1"
    assert client.post.call_args.kwargs["json"]["languageCode"] == "ru"
    client.post.assert_called_once()

@pytest.mark.parametrize("status", ["PENDING", "RUNNING", "THROTTLED"])
def test_comet_pending(status):
    client = Mock()
    client.get.return_value.json.return_value = {"status": status}
    assert comet_eleven_status(client, "key", "task-1") is None
    client.post.assert_not_called()

def test_comet_success():
    client = Mock()
    client.get.return_value.json.return_value = {"status": "SUCCEEDED", "output": ["https://example.com/audio.mp3"]}
    assert comet_eleven_status(client, "key", "task-1") == "https://example.com/audio.mp3"

def test_comet_failed():
    client = Mock()
    client.get.return_value.json.return_value = {"status": "FAILED"}
    with pytest.raises(RuntimeError):
        comet_eleven_status(client, "key", "task-1")
    client.post.assert_not_called()


@pytest.mark.parametrize("cost,want", [("0.0123", "0.0123"), (0, "0"), ("NaN", None), (-1, None), (True, None)])
def test_comet_retains_only_explicit_finite_usd_charge(cost, want):
    client = Mock()
    client.get.return_value.json.return_value = {"status": "SUCCEEDED", "output": ["https://example.com/audio.mp3"], "cost_usd": cost}
    metadata = {}
    comet_eleven_status(client, "key", "task-1", metadata=metadata)
    assert metadata.get("provider_cost_usd") == want
