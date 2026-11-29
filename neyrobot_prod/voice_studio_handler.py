import asyncio
import os
from pathlib import Path
import httpx
from .voice_preview_batch import prepare_openai_batch

_lock = asyncio.Lock()

def _prepare(budget):
    key = os.getenv("OPENAI_TTS_KEY") or os.getenv("OPENAI_API_KEY") or ""
    base = os.getenv("OPENAI_TTS_BASE_URL") or os.getenv("OPENAI_BASE_URL") or "https://api.openai.com/v1"
    with httpx.Client(timeout=90, follow_redirects=False) as client:
        return prepare_openai_batch(Path("/data/voice_studio/previews"), client, base, key, max_requests=budget)

async def run_voice_studio(update, context, owner_id):
    msg = update.effective_message
    if not owner_id or not update.effective_user or update.effective_user.id != owner_id:
        await msg.reply_text("Тест доступен только владельцу.")
        return
    if os.getenv("NEYRONIX_VOICE_QA_ENABLED", "1") != "1":
        await msg.reply_text("Тест отключён.")
        return
    args = context.args
    if args == ["listen"]:
        budget = 0
    elif len(args) == 2 and args[0] == "confirm" and args[1] in ("1", "2", "3", "4"):
        budget = int(args[1])
    else:
        await msg.reply_text("Прослушать кеш: /voice_studio_test listen\nСоздать до 4 новых платных образцов: /voice_studio_test confirm 4")
        return
    if _lock.locked():
        await msg.reply_text("Тест уже выполняется.")
        return
    async with _lock:
        try:
            previews = await asyncio.to_thread(_prepare, budget)
        except Exception:
            await msg.reply_text("Ошибка подготовки образцов. Автоматического повтора нет. Сохранённые образцы доступны через listen.")
            return
        await msg.reply_text(f"Готовых образцов: {len(previews)} из 13.")
        for voice, path in previews.items():
            with path.open("rb") as audio:
                await msg.reply_audio(audio=audio, caption=voice.title(), title=voice.title(), performer="OpenAI", filename=f"{voice}.mp3")
