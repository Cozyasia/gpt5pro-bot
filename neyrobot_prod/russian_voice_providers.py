"""Russian speech adapters; no automatic retries or wallet mutations."""
from urllib.parse import quote

def _audio(response):
    response.raise_for_status()
    data = response.content
    if not data or len(data) > 8 * 1024 * 1024:
        raise ValueError("Invalid audio size")
    if not (data.startswith(b"ID3") or (len(data) >= 2 and data[0] == 255 and data[1] & 224 == 224)):
        raise ValueError("Expected MP3")
    return data

def elevenlabs_speech(client, api_key, voice_id, text):
    if not api_key or not voice_id or not text or len(text) > 1000:
        raise ValueError("Missing credentials, voice or valid text")
    return _audio(client.post(
        "https://api.elevenlabs.io/v1/text-to-speech/" + quote(voice_id, safe=""),
        headers={"xi-api-key": api_key},
        params={"output_format": "mp3_44100_128"},
        json={"text": text, "model_id": "eleven_multilingual_v2", "language_code": "ru"},
    ))

def yandex_speech(client, api_key, voice_id, text, folder_id=None):
    if not api_key or not voice_id or not text or len(text) > 1000:
        raise ValueError("Missing credentials, voice or valid text")
    data = {"text": text, "lang": "ru-RU", "voice": voice_id, "format": "mp3"}
    if folder_id:
        data["folderId"] = folder_id
    return _audio(client.post(
        "https://tts.api.cloud.yandex.net/speech/v1/tts:synthesize",
        headers={"Authorization": "Api-Key " + api_key}, data=data,
    ))
