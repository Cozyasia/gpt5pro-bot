"""Provider-independent voice catalog. Candidates require listening QA before publication."""
from dataclasses import dataclass
import hashlib
import json

@dataclass(frozen=True)
class Voice:
    provider: str
    model: str
    voice_id: str
    label: str
    language: str = "ru"
    approved: bool = False

OPENAI_VOICES = tuple(
    Voice("openai", "gpt-4o-mini-tts", name, name.title())
    for name in ("alloy", "ash", "ballad", "coral", "echo", "fable", "nova",
                 "onyx", "sage", "shimmer", "verse", "marin", "cedar")
)

STYLES = {
    "natural": "Естественная разговорная речь, правильные русские ударения и паузы.",
    "business": "Спокойная деловая речь, чёткая дикция.",
    "emotional": "Выразительная естественная речь без переигрывания.",
    "cinematic": "Кинематографическая подача с естественными паузами.",
    "advert": "Энергичная рекламная подача без крика.",
}

def preview_key(voice: Voice, text: str, instructions: str) -> str:
    payload = [voice.provider, voice.model, voice.voice_id, voice.language,
               text, instructions, "mp3", 1]
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False).encode()).hexdigest()

def published_voices(voices=OPENAI_VOICES):
    return tuple(voice for voice in voices if voice.approved)
