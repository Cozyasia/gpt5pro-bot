from pathlib import Path

path = Path("/app/main.py")
source = path.read_text(encoding="utf-8")
anchor = '    app.add_handler(CommandHandler("video_translation_sync_test", cmd_owner_translation_sync_test), group=-4)'
if source.count(anchor) != 1:
    raise RuntimeError("Voice QA registration anchor missing or ambiguous")
replacement = anchor + '''
    from neyrobot_prod.voice_quality_handler import run_voice_quality
    async def cmd_voice_quality_test(update, context):
        await run_voice_quality(update, context, OWNER_ID)
    app.add_handler(CommandHandler("voice_quality_test", cmd_voice_quality_test), group=-4)
    from neyrobot_prod.voice_studio_handler import run_voice_studio
    async def cmd_voice_studio_test(update, context):
        await run_voice_studio(update, context, OWNER_ID)
    app.add_handler(CommandHandler("voice_studio_test", cmd_voice_studio_test), group=-4)
    from neyrobot_prod.russian_voice_qa_handler import run_russian_voice_qa
    async def cmd_russian_voice_test(update, context):
        await run_russian_voice_qa(update, context, OWNER_ID)
    app.add_handler(CommandHandler("russian_voice_test", cmd_russian_voice_test), group=-4)
    from neyrobot_prod.voice_catalog_handler import run_catalog_command, install_startup
    async def cmd_voice_catalog_test(update, context):
        await run_catalog_command(update, context, OWNER_ID)
    app.add_handler(CommandHandler("voice_catalog_test", cmd_voice_catalog_test), group=-4)
    install_startup(app, OWNER_ID)
    from telegram.ext import CallbackQueryHandler as VoiceStudioCallbackHandler
    from neyrobot_prod.voice_public_ui import open_studio, studio_callback
    async def cmd_voice_studio_ui(update, context):
        await open_studio(update, context, OWNER_ID)
    async def cmd_voice_exit_menu(update, context):
        _clear_transient_flows(context)
        await update.effective_message.reply_text("🏠 Главное меню", reply_markup=main_kb)
    async def cb_voice_studio_ui(update, context):
        await studio_callback(update, context, OWNER_ID, cmd_voice_exit_menu)
    app.add_handler(CommandHandler("voice_studio", cmd_voice_studio_ui), group=-5)
    app.add_handler(VoiceStudioCallbackHandler(cb_voice_studio_ui, pattern=r"^vstudio:"), group=-5)
'''
updated = source.replace(anchor, replacement, 1)
compile(updated, str(path), "exec")
path.write_text(updated, encoding="utf-8")
