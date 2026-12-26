"""Owner-only batch QA and explicitly configured one-campaign startup execution."""
import asyncio
import json
import logging
import os
from pathlib import Path

import httpx
from telegram.error import RetryAfter

from .voice_catalog_qa import build_bundle, prepare_catalog
from .voice_preview_io import write_json

logger = logging.getLogger(__name__)
_lock = asyncio.Lock()
ROOT = Path("/data/voice_studio/previews")
MANUAL_RUN_ID = "ru-catalog-20261130-v1"


def _prepare(root, run_id, budget):
    key = os.getenv("COMET_API_KEY") or os.getenv("COMETAPI_KEY") or ""
    with httpx.Client(timeout=30, follow_redirects=False) as client:
        return prepare_catalog(root, client, key, run_id=run_id, max_requests=budget)


async def deliver_catalog(bot, owner_id, root, report, *, redeliver=False):
    root = Path(root)
    journal = root / ("delivery-" + report["run_id"] + ".json")
    state = json.loads(journal.read_text()) if journal.exists() else {}
    if redeliver:
        state = {}

    async def send_once(identity, send):
        if identity in state:
            return
        state[identity] = "started"
        write_json(journal, state)
        try:
            try:
                message = await send()
            except RetryAfter as exc:
                delay = exc.retry_after
                seconds = delay.total_seconds() if hasattr(delay, "total_seconds") else float(delay)
                if not 0 <= seconds <= 59:
                    raise
                # Telegram explicitly rejected this call, so no delivery is ambiguous.
                await asyncio.sleep(seconds + 0.5)
                message = await send()
        except Exception as exc:
            state[identity] = "uncertain"
            logger.warning("VOICE_CATALOG_DELIVERY item=%s state=uncertain error=%s", identity, type(exc).__name__)
        else:
            state[identity] = {"state": "sent", "message_id": getattr(message, "message_id", None)}
            logger.info("VOICE_CATALOG_DELIVERY item=%s state=sent", identity)
        write_json(journal, state)
        await asyncio.sleep(1.05)  # Keep the owner pack below Telegram's private-chat burst rate.

    for gender, label in (("male", "Мужские"), ("female", "Женские")):
        await send_once("heading:" + gender, lambda label=label: bot.send_message(
            chat_id=owner_id, text=label + " голоса Eleven v4 · русский текст. Группа новых кандидатов требует подтверждения при прослушивании."))
        for row in report["voices"]:
            if row["gender"] != gender or row["state"] != "ready":
                continue
            async def send_audio(row=row):
                with (root / row["sample_file"]).open("rb") as audio:
                    return await bot.send_audio(chat_id=owner_id, audio=audio, title=row["voice_id"],
                        performer="NEYRONIX · Eleven v4", filename=row["voice_id"] + ".mp3",
                        caption=f"{row['voice_id']} · {row['duration_seconds']:.1f} с · требуется сравнительное прослушивание")
            await send_once("audio:" + row["voice_id"], send_audio)

    bundle = await asyncio.to_thread(build_bundle, root, report)
    async def send_bundle():
        with bundle.open("rb") as document:
            return await bot.send_document(chat_id=owner_id, document=document, filename=bundle.name,
                caption=f"Готово {report['ready']}/20. В архиве две группы, manifest.json и listening.csv. "
                        f"Новых запросов зарезервировано: {report['requests_reserved']}; "
                        f"резервная оценка ${report['reserved_estimate_usd']}. Фактические списания см. в манифесте; null = не сообщены.")
    await send_once("bundle:" + str(report["ready"]), send_bundle)
    sent = sum(isinstance(v, dict) and v.get("state") == "sent" for k, v in state.items() if k.startswith("audio:"))
    logger.info("VOICE_CATALOG_COMPLETE run=%s ready=%s delivered=%s requests_reserved=%s reserved_estimate_usd=%s",
                report["run_id"], report["ready"], sent, report["requests_reserved"], report["reserved_estimate_usd"])
    return state


async def execute_catalog(bot, owner_id, *, run_id, budget, redeliver=False, root=ROOT):
    if not owner_id or os.getenv("NEYRONIX_VOICE_QA_ENABLED", "1") != "1":
        return
    if _lock.locked():
        return
    async with _lock:
        # Verify the owner can receive a message before any paid submission.
        await bot.send_message(chat_id=owner_id, text="NEYRONIX Voice Studio: собираю единый комплект из 20 голосов. Сохранённые образцы использую повторно; новые кандидаты остаются закрыты от публикации.")
        report = await asyncio.to_thread(_prepare, root, run_id, budget)
        return await deliver_catalog(bot, owner_id, root, report, redeliver=redeliver)


async def run_catalog_command(update, context, owner_id):
    message = update.effective_message
    if (not owner_id or not update.effective_user or update.effective_user.id != owner_id
            or not update.effective_chat or update.effective_chat.id != owner_id):
        await message.reply_text("Тест доступен только владельцу в личном чате.")
        return
    if os.getenv("NEYRONIX_VOICE_QA_ENABLED", "1") != "1":
        await message.reply_text("Тест отключён.")
        return
    args = context.args
    if args == ["listen"]:
        budget = 0
    elif len(args) == 2 and args[0] == "confirm" and args[1].isdigit() and 1 <= int(args[1]) <= 17:
        budget = int(args[1])
    else:
        await message.reply_text("Единый комплект: /voice_catalog_test listen\nДо 17 новых коротких образцов: /voice_catalog_test confirm 17. Резервная оценка до $0.85, фактическое списание может отличаться. Повтор команды не увеличивает бюджет кампании.")
        return
    if _lock.locked():
        await message.reply_text("Комплект уже готовится.")
        return
    try:
        await execute_catalog(context.bot, owner_id, run_id=MANUAL_RUN_ID, budget=budget,
                              redeliver=args == ["listen"])
    except Exception as exc:
        logger.warning("VOICE_CATALOG_FAILED error=%s", type(exc).__name__)
        await message.reply_text("Не удалось завершить комплект. Задачи сохранены; автоматической повторной оплаты нет. /voice_catalog_test listen восстанавливает задачи и доставку.")


def install_startup(app, owner_id):
    run_id = os.getenv("NEYRONIX_VOICE_QA_RUN_ID", "")
    if not run_id or not owner_id or os.getenv("NEYRONIX_VOICE_QA_ENABLED", "1") != "1":
        return
    if app.bot_data.get("voice_catalog_startup_installed"):
        return
    app.bot_data["voice_catalog_startup_installed"] = True
    previous = app.post_init

    async def background():
        try:
            budget = int(os.getenv("NEYRONIX_VOICE_QA_MAX_REQUESTS", "0"))
            await execute_catalog(app.bot, owner_id, run_id=run_id, budget=budget)
        except Exception as exc:
            logger.warning("VOICE_CATALOG_STARTUP_FAILED error=%s", type(exc).__name__)

    async def post_init(application):
        if previous is not None:
            await previous(application)
        task = asyncio.create_task(background(), name="voice-catalog-owner-qa")
        application.bot_data["voice_catalog_startup_task"] = task
    app.post_init = post_init
