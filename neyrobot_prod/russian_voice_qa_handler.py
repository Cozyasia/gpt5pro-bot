import asyncio
import logging
import os
from pathlib import Path
import httpx
from .russian_voice_preview import prepare_russian_preview
from .comet_voice_preview import prepare_comet_preview

_lock = asyncio.Lock()
logger = logging.getLogger(__name__)

def _prepare(provider, voice, budget):
    if provider == "comet":
        with httpx.Client(timeout=30, follow_redirects=False) as client:
            path = prepare_comet_preview(Path("/data/voice_studio/previews"), client, os.getenv("COMET_API_KEY", ""), voice, confirm=bool(budget))
            return {voice: path} if path else {}
    key = os.getenv("ELEVENLABS_API_KEY" if provider == "elevenlabs" else "YANDEX_SPEECHKIT_API_KEY", "")
    with httpx.Client(timeout=60, follow_redirects=False) as client:
        return prepare_russian_preview(Path("/data/voice_studio/previews"), client,
            provider, voice, key, max_requests=budget,
            folder_id=os.getenv("YANDEX_FOLDER_ID"))

async def run_russian_voice_qa(update, context, owner_id):
    msg = update.effective_message
    if not owner_id or not update.effective_user or update.effective_user.id != owner_id:
        await msg.reply_text("Тест доступен только владельцу.")
        return
    if os.getenv("NEYRONIX_VOICE_QA_ENABLED", "1") != "1":
        await msg.reply_text("Тест отключён.")
        return
    args = context.args
    if len(args) != 3 or args[0] not in ("elevenlabs", "yandex", "comet") or args[2] not in ("listen", "confirm") or not args[1].isascii() or not args[1].replace("-", "").replace("_", "").isalnum() or len(args[1]) > 80:
        await msg.reply_text("Формат: /russian_voice_test yandex alena listen или confirm. Для ElevenLabs и Comet укажите ID голоса: /russian_voice_test comet ID confirm.")
        return
    if _lock.locked():
        await msg.reply_text("Тест уже выполняется.")
        return
    async with _lock:
        await msg.reply_text("Запрос принят. Проверяю кеш и состояние генерации.")
        try:
            previews = await asyncio.to_thread(_prepare, args[0], args[1], int(args[2] == "confirm"))
            if not previews:
                await msg.reply_text("Образец не сохранён. Для одного платного запроса используйте confirm.")
                return
            for voice, path in previews.items():
                with path.open("rb") as audio:
                    await msg.reply_audio(audio=audio, caption=f"{args[0]} · {voice}", title=voice, performer=args[0], filename=f"{voice}.mp3")
        except Exception as exc:
            detail = type(exc).__name__
            if isinstance(exc, httpx.HTTPStatusError):
                detail += f" HTTP {exc.response.status_code}"
            if isinstance(exc, ValueError):
                safe_reasons = ("Unverified output host; task receipt retained", "Audio too large", "Expected MP3", "Missing Comet API key")
                if str(exc) in safe_reasons:
                    detail += ": " + str(exc)
                else:
                    detail += ": invalid provider response or receipt"
            logger.warning("Voice QA failed: provider=%s voice=%s error=%s", args[0], args[1], detail)
            await msg.reply_text(f"Ошибка {args[0]}: {detail}. Автоповтора нет.")
