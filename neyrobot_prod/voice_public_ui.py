"""Voice selection UI; never invokes a paid provider."""
import sqlite3
from pathlib import Path
from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ApplicationHandlerStop
from .voice_catalog import published_voices, preview_key
from .voice_quality_test import SAMPLE, INSTRUCTIONS

ROOT = Path("/data/voice_studio/previews")

def available(root=ROOT):
    return tuple(v for v in published_voices() if sample_path(v, root).is_file())

def sample_path(voice, root=ROOT):
    return Path(root) / (preview_key(voice, SAMPLE, INSTRUCTIONS) + ".mp3")

def preferences(user, action=None, voice=None, root=ROOT):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(root / "preferences.sqlite3", timeout=10) as db:
        db.execute("CREATE TABLE IF NOT EXISTS selected (uid INTEGER PRIMARY KEY, voice TEXT NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS favorites (uid INTEGER, voice TEXT, PRIMARY KEY(uid,voice))")
        if action == "choose":
            db.execute("INSERT OR REPLACE INTO selected VALUES (?,?)", (user, voice))
        elif action == "favorite":
            db.execute("INSERT OR IGNORE INTO favorites VALUES (?,?)", (user, voice))
        elif action == "remove":
            db.execute("DELETE FROM favorites WHERE uid=? AND voice=?", (user, voice))
        selected = db.execute("SELECT voice FROM selected WHERE uid=?", (user,)).fetchone()
        favorites = {r[0] for r in db.execute("SELECT voice FROM favorites WHERE uid=?", (user,))}
        return selected[0] if selected else None, favorites

def button(label, action):
    return InlineKeyboardButton(label, callback_data="vstudio:" + action)

def menu(user, group=None, index=0, root=ROOT):
    selected, favorites = preferences(user, root=root)
    voices = available(root)
    if group not in ("male", "female", "favorites"):
        return ("🎙 NEYRONIX Voice Studio · Русский\nВыбранный голос: " + (selected or "не выбран"),
                InlineKeyboardMarkup([[button("👨 Мужские · " + str(sum(v.gender=="male" for v in voices)), "male:0"),
                button("👩 Женские · " + str(sum(v.gender=="female" for v in voices)), "female:0")],
                [button("⭐ Избранное", "favorites:0")], [button("🏠 Главное меню", "exit")]]))
    items = [v for v in voices if (v.voice_id in favorites if group=="favorites" else v.gender==group)]
    if not items:
        return "Нет доступных голосов.", InlineKeyboardMarkup([[button("Назад", "home")]])
    index %= len(items)
    v = items[index]
    return (f"🎙 {v.label} · {index+1}/{len(items)}\nEleven v4 · Русский\nПрослушивание бесплатно.",
        InlineKeyboardMarkup([[button("🎧 Прослушать", "play:"+v.voice_id)],
        [button("◀", f"{group}:{(index-1)%len(items)}"), button("▶", f"{group}:{(index+1)%len(items)}")],
        [button("Убрать из избранного" if v.voice_id in favorites else "⭐ В избранное", ("remove:" if v.voice_id in favorites else "favorite:")+v.voice_id)],
        [button("✅ Выбрать", "choose:"+v.voice_id)], [button("Назад", "home")]]))

async def open_studio(update, context, owner_id):
    if update.effective_chat.type != "private" or update.effective_user.id != owner_id:
        return
    text, keyboard = menu(update.effective_user.id)
    await update.effective_message.reply_text(text, reply_markup=keyboard)
    raise ApplicationHandlerStop

async def studio_callback(update, context, owner_id, exit_menu=None):
    q = update.callback_query
    if update.effective_chat.type != "private" or update.effective_user.id != owner_id:
        await q.answer("Тест доступен владельцу.")
        raise ApplicationHandlerStop
    uid = update.effective_user.id
    action, _, value = q.data.removeprefix("vstudio:").partition(":")
    if action == "exit":
        await q.answer()
        if exit_menu is not None:
            await exit_menu(update, context)
        raise ApplicationHandlerStop
    if action in ("play","choose","favorite","remove"):
        voice = next((v for v in available() if v.voice_id==value), None)
        if voice is None:
            await q.answer("Образец недоступен.")
        elif action=="play":
            await q.answer()
            with sample_path(voice).open("rb") as audio:
                await q.message.reply_audio(audio=audio, title=voice.label, performer="NEYRONIX · Eleven v4",
                    reply_markup=InlineKeyboardMarkup([[button("✅ Выбрать " + voice.label, "choose:"+voice.voice_id)]]))
        else:
            preferences(uid, action, voice.voice_id)
            await q.answer("Сохранено")
            text, keyboard = menu(uid)
            if getattr(q.message, "audio", None):
                await q.message.reply_text(text, reply_markup=keyboard)
            else:
                await q.edit_message_text(text, reply_markup=keyboard)
    else:
        await q.answer()
        text, keyboard = menu(uid, action, int(value) if value.isdigit() else 0)
        await q.edit_message_text(text, reply_markup=keyboard)
    raise ApplicationHandlerStop
