"""Owner QA preview preparation for explicitly configured Russian voices."""
from .voice_catalog import Voice
from .voice_preview_cache import prepare_previews
from .voice_quality_test import SAMPLE, INSTRUCTIONS
from .russian_voice_providers import elevenlabs_speech, yandex_speech

def prepare_russian_preview(directory, client, provider, voice_id, api_key, *, max_requests=0, folder_id=None):
    if provider not in ("elevenlabs", "yandex"):
        raise ValueError("Unsupported provider")
    if not voice_id or max_requests not in (0, 1):
        raise ValueError("Expected one voice and explicit request budget")
    model = "eleven_multilingual_v2" if provider == "elevenlabs" else "speechkit-v1"
    voice = Voice(provider, model, voice_id, voice_id)
    def synthesize(item, text, instructions):
        if provider == "elevenlabs":
            return elevenlabs_speech(client, api_key, item.voice_id, text)
        return yandex_speech(client, api_key, item.voice_id, text, folder_id)
    return prepare_previews((voice,), SAMPLE, INSTRUCTIONS, directory,
                            synthesize, max_requests=max_requests)
