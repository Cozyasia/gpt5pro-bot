"""Owner-only voice QA building blocks; no network or billing side effects."""
from dataclasses import dataclass

SAMPLE = "Всем привет! Сегодня я хочу рассказать вам кое-что интересное. Представьте, что теперь любое видео можно перевести на русский язык."
INSTRUCTIONS = "Говори на естественном русском языке, без иностранного акцента. Используй разговорную интонацию, правильные ударения, естественные паузы и умеренный темп. Не добавляй слова."

@dataclass(frozen=True)
class VoiceSample:
    label: str
    payload: dict

def build_samples(configured_model: str, configured_voice: str) -> tuple[VoiceSample, ...]:
    if not configured_model.strip() or not configured_voice.strip():
        raise ValueError("Current TTS model and voice are required")
    baseline = dict(model=configured_model, voice=configured_voice, input=SAMPLE, response_format="mp3")
    return (
        VoiceSample("Текущий голос", baseline),
        VoiceSample("Новый мужской голос", dict(model="gpt-4o-mini-tts", voice="onyx", input=SAMPLE, instructions=INSTRUCTIONS, response_format="mp3")),
        VoiceSample("Новый женский голос", dict(model="gpt-4o-mini-tts", voice="nova", input=SAMPLE, instructions=INSTRUCTIONS, response_format="mp3")),
    )
