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
    gender: str = "unspecified"

OPENAI_VOICES = tuple(
    Voice("openai", "gpt-4o-mini-tts", name, name.title())
    for name in ("alloy", "ash", "ballad", "coral", "echo", "fable", "nova",
                 "onyx", "sage", "shimmer", "verse", "marin", "cedar")
)

COMET_VOICES = (
    Voice("comet", "eleven_v4", "Maya", "Maya", approved=True, gender="female"),
    Voice("comet", "eleven_v4", "James", "James", approved=True, gender="male"),
    Voice("comet", "eleven_v4", "Bernard", "Bernard", approved=True, gender="male"),
    Voice("comet", "eleven_v4", "Ella", "Ella", gender="female"),
)
# Documented preset IDs; grouping is provisional until Russian listening QA.
# Owner listening approval 2026-11-30; Serene remains unavailable.
CATALOG_VOICES = COMET_VOICES[:3] + tuple(
    Voice("comet", "eleven_v4", name, name, approved=name != "Serene", gender=gender)
    for gender, names in (
        ("male", ("Mark", "Clint", "Chad", "Elias", "Elliot", "Martin", "Noah", "Vincent")),
        ("female", ("Serene", "Mabel", "Leslie", "Eleanor", "Sandra", "Kylie", "Lara", "Marlene", "Miriam")),
    )
    for name in names
)
RESERVE_VOICES = (COMET_VOICES[3],)
COMET_VOICES = CATALOG_VOICES + RESERVE_VOICES
ALL_VOICES = OPENAI_VOICES + COMET_VOICES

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

def published_voices(voices=ALL_VOICES):
    return tuple(voice for voice in voices if voice.approved)
