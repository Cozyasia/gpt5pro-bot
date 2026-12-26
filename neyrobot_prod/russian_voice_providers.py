"""Russian speech adapters; no automatic retries or wallet mutations."""
from urllib.parse import quote
from decimal import Decimal, InvalidOperation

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


def comet_eleven_submit(client, api_key, voice_id, text):
    """Submit exactly one billable task; caller must explicitly authorize it."""
    if not api_key or not voice_id or not text or len(text) > 1000:
        raise ValueError("Missing credentials, voice or valid text")
    response = client.post(
        "https://api.cometapi.com/runwayml/v1/text_to_speech",
        headers={"Authorization": "Bearer " + api_key, "X-Runway-Version": "2024-11-06"},
        json={"model": "eleven_v4", "promptText": text,
              "voice": {"type": "runway-preset", "presetId": voice_id},
              "languageCode": "ru"},
    )
    response.raise_for_status()
    task_id = response.json().get("id")
    if not isinstance(task_id, str) or not task_id or len(task_id) > 128:
        raise ValueError("Missing task ID; do not resubmit automatically")
    return task_id


def comet_eleven_status(client, api_key, task_id, *, metadata=None):
    """Poll once; never submit a replacement task on failure."""
    if not api_key or not task_id or len(task_id) > 128:
        raise ValueError("Invalid task credentials")
    response = client.get(
        "https://api.cometapi.com/runwayml/v1/tasks/" + quote(task_id, safe=""),
        headers={"Authorization": "Bearer " + api_key, "X-Runway-Version": "2024-11-06"},
    )
    response.raise_for_status()
    payload = response.json()
    if metadata is not None and isinstance(payload, dict):
        # Never infer a USD charge from credits, quota or a marketing price.
        usage = payload.get("usage")
        value = payload.get("cost_usd", usage.get("cost_usd") if isinstance(usage, dict) else None)
        if value is not None and not isinstance(value, bool):
            try:
                amount = Decimal(str(value))
                if amount.is_finite() and 0 <= amount <= Decimal("1000000"):
                    metadata["provider_cost_usd"] = str(amount)
            except InvalidOperation:
                pass
    status = payload.get("status")
    if status in ("PENDING", "RUNNING", "THROTTLED"):
        return None
    if status != "SUCCEEDED":
        raise RuntimeError("Speech task failed or returned unknown status")
    output = payload.get("output")
    if not isinstance(output, list) or not output or not isinstance(output[0], str):
        raise ValueError("Missing speech output")
    from urllib.parse import urlsplit
    url = urlsplit(output[0])
    if url.scheme != "https" or not url.hostname or url.username or url.password:
        raise ValueError("Invalid speech output URL")
    return output[0]
