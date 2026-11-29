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
