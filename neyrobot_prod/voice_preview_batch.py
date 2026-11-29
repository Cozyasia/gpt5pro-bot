"""Generate candidate previews only with explicit request authorization."""
from .voice_catalog import OPENAI_VOICES
from .voice_quality_test import SAMPLE, INSTRUCTIONS
from .voice_preview_cache import prepare_previews

def prepare_openai_batch(directory, client, base_url, api_key, *, max_requests=0):
    def synthesize(voice, text, instructions):
        if not api_key or not base_url.startswith("https://"):
            raise ValueError("Missing secure TTS configuration")
        response = client.post(
            base_url.rstrip("/") + "/audio/speech",
            headers={"Authorization": "Bearer " + api_key},
            json={"model": voice.model, "voice": voice.voice_id,
                  "input": text, "instructions": instructions,
                  "response_format": "mp3"},
        )
        response.raise_for_status()
        if not response.headers.get("content-type", "").startswith("audio/"):
            raise ValueError("Expected audio response")
        return response.content
    return prepare_previews(OPENAI_VOICES, SAMPLE, INSTRUCTIONS, directory,
                            synthesize, max_requests=max_requests)
