"""Isolated opt-in voice QA; never touches user wallet or video providers."""
import asyncio
import io
import os
import time
import httpx
from .voice_quality_test import build_samples

_lock = asyncio.Lock()
_last_attempt = None

async def run_voice_quality(update, context, owner_id):
    global _last_attempt
    msg = update.effective_message
    if not owner_id or not update.effective_user or update.effective_user.id != owner_id:
        await msg.reply_text("Тест доступен только владельцу.")
        return
    if os.getenv("NEYRONIX_VOICE_QA_ENABLED", "1") != "1":
        await msg.reply_text("Закрытый тест озвучки отключён.")
        return
    if context.args != ["confirm"]:
        await msg.reply_text("Три платных запроса TTS без Kling. Для запуска: /voice_quality_test confirm")
        return
    key = os.getenv("OPENAI_TTS_KEY") or os.getenv("OPENAI_API_KEY")
    base = (os.getenv("OPENAI_TTS_BASE_URL") or os.getenv("OPENAI_BASE_URL") or "https://api.openai.com/v1").rstrip("/")
    model = os.getenv("OPENAI_TTS_MODEL", "")
    voice = os.getenv("OPENAI_TTS_VOICE", "")
    if not key or not model or not voice or not base.startswith("https://"):
        await msg.reply_text("Не настроены параметры контрольного TTS.")
        return
    if _lock.locked():
        await msg.reply_text("Тест уже выполняется.")
        return
    async with _lock:
        now = time.monotonic()
        if _last_attempt is not None and now - _last_attempt < 600:
            await msg.reply_text("Повторный тест доступен через 10 минут после предыдущего запуска.")
            return
        _last_attempt = now
        async with httpx.AsyncClient(timeout=90, follow_redirects=False) as client:
            for index, sample in enumerate(build_samples(model, voice), 1):
                try:
                    response = await client.post(base + "/audio/speech", headers={"Authorization": "Bearer " + key}, json=sample.payload)
                    response.raise_for_status()
                    if not response.content or not response.headers.get("content-type", "").startswith("audio/"):
                        raise ValueError("Invalid audio response")
                    audio = io.BytesIO(response.content)
                    audio.name = f"voice_qa_{index}.mp3"
                    await msg.reply_audio(audio=audio, caption=sample.label)
                except Exception:
                    await msg.reply_text(f"Вариант {index}: ошибка генерации или доставки. Повторных запросов не выполняю.")
                    return
