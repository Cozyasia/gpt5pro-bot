"""Session selection of existing voices, not synthetic voice design."""
from dataclasses import dataclass, field
from .voice_catalog import ALL_VOICES

MAX_PER_GENDER = 30

@dataclass
class VoiceSelection:
    seen: dict = field(default_factory=lambda: {"male": set(), "female": set()})

    def next_voice(self, gender, voices=ALL_VOICES):
        if gender not in self.seen:
            raise ValueError("Unsupported gender")
        seen = self.seen[gender]
        if len(seen) >= MAX_PER_GENDER:
            return None
        for voice in voices:
            key = (voice.provider, voice.model, voice.voice_id)
            if voice.approved and voice.language == "ru" and voice.gender == gender and key not in seen:
                seen.add(key)
                return voice
        return None
