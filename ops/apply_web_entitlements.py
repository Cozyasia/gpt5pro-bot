from pathlib import Path

path=Path("/app/main.py")
source=path.read_text(encoding="utf-8")
marker="    class CheckoutWebhookApp(tornado.web.Application):"
if source.count(marker)!=1:
    raise RuntimeError("Entitlement route insertion point missing or ambiguous")
source=source.replace(marker,"    from neyrobot_prod.web_entitlements import make_handler\n    EntitlementHandler = make_handler(BOT_TOKEN, is_unlimited, OWNER_ID)\n    from neyrobot_prod.web_avatar_bridge import make_handler as make_avatar_handler\n    AvatarRelayHandler = make_avatar_handler(BOT_TOKEN, OWNER_ID, is_unlimited, DB_PATH)\n    from neyrobot_prod.web_character_bridge import make_handler as make_character_handler\n    CharacterRelayHandler = make_character_handler(BOT_TOKEN, OWNER_ID, is_unlimited, DB_PATH, globals())\n    from neyrobot_prod.web_media_store import make_handler as make_media_handler\n    WebMediaHandler = make_media_handler(BOT_TOKEN)\n    from neyrobot_prod.web_wallet_audit import make_handler as make_wallet_audit_handler\n    WebWalletAuditHandler = make_wallet_audit_handler(BOT_TOKEN, DB_PATH, _usd_to_credits)\n    from neyrobot_prod.web_wallet_transactions import make_handler as make_wallet_tx_handler\n    WebWalletTxHandler = make_wallet_tx_handler(BOT_TOKEN, DB_PATH, _credits_to_usd, is_unlimited, OWNER_ID)\n    from neyrobot_prod.web_live_search import make_handler as make_live_search_handler\n    WebLiveSearchHandler = make_live_search_handler(BOT_TOKEN, is_unlimited, OWNER_ID, _tavily_live_search_context, lambda: bool(TAVILY_API_KEY and LIVE_SEARCH_ENABLED))\n    from neyrobot_prod.web_pricing import make_handler as make_pricing_handler\n    from neyrobot_prod.credit_store_v201 import catalog as pricing_catalog\n    WebPricingHandler = make_pricing_handler(BOT_TOKEN, globals(), pricing_catalog)\n    from neyrobot_prod.web_payment_audit import make_handler as make_payment_audit_handler\n    WebPaymentAuditHandler = make_payment_audit_handler(BOT_TOKEN, DB_PATH)\n\n"+marker)
marker='                (r"/webapp/checkout/?", CheckoutBridgeHandler),'
if source.count(marker)!=1:
    raise RuntimeError("Checkout route insertion point missing or ambiguous")
source=source.replace(marker,marker+'\n                (r"/internal/web-entitlement/?", EntitlementHandler),\n                (r"/internal/web-avatar/?", AvatarRelayHandler),\n                (r"/internal/web-character/?", CharacterRelayHandler),\n                (r"/internal/web-media/(?P<key>.+)", WebMediaHandler),\n                (r"/internal/web-wallet-audit/?", WebWalletAuditHandler),\n                (r"/internal/web-wallet-tx/?", WebWalletTxHandler),\n                (r"/internal/web-live-search/?", WebLiveSearchHandler),\n                (r"/internal/web-pricing/?", WebPricingHandler),\n                (r"/internal/web-payment-audit/?", WebPaymentAuditHandler),')
# Web reservations remain until explicit reconciliation, not legacy timeout release.
old="feature NOT IN ('marketplace_cards','image_to_video_kling','revive_photo_kling','video_translation_lipsync') AND created_ts<?"
if source.count(old)!=2:
    raise RuntimeError("Legacy reservation expiry pattern changed")
source=source.replace(old,"feature NOT IN ('marketplace_cards','image_to_video_kling','revive_photo_kling','video_translation_lipsync','web_generation') AND created_ts<?")
# All legacy direct debits must honor Web and Telegram holds atomically.
start=source.index("def _wallet_total_take(user_id: int, usd: float) -> bool:")
end=source.index("\n# ───────── Лимиты/цены",start)
source=source[:start]+'''def _wallet_total_take(user_id: int, usd: float) -> bool:
    from neyrobot_prod.web_wallet_transactions import debit_available
    return debit_available(DB_PATH, int(user_id), usd, _credit_release_stale)

'''+source[end:]
# The verified direct model gets an exact, single-request contract.
image_marker="async def _generate_openai_image_bytes(prompt: str) -> bytes | None:\n"
if source.count(image_marker)!=1:
    raise RuntimeError("Image adapter insertion point changed")
source=source.replace(image_marker,image_marker+'''    if IMAGES_MODEL == "gpt-image-2.6-flare":
        from neyrobot_prod.image_parity import direct_image
        try:
            return await asyncio.to_thread(direct_image, oai_img, prompt)
        except Exception as exc:
            log.warning("Verified image request failed: %s", type(exc).__name__)
            return None
''')
# Replace only the original default; preserve any explicit operator override.
old_model='IMAGES_MODEL        = os.environ.get("OPENAI_IMAGE_MODEL", "gpt-image-2.5-sunburst").strip() or "gpt-image-2.5-sunburst"'
if source.count(old_model)!=1:
    raise RuntimeError("Image model default changed")
source=source.replace(old_model,old_model.replace("gpt-image-2.5-sunburst","gpt-image-2.6-flare"))
nano_marker='    img_b64, mime = _prepare_reference_image_for_gemini(img_bytes, AI_SELFIE_MAX_SIDE)\n    mime = mime or "image/jpeg"\n'
if source.count(nano_marker)!=1:
    raise RuntimeError("Nano Banana insertion point changed")
source=source.replace(nano_marker,nano_marker+'''    if COMET_IMAGE_EDIT_MODEL == "gemini-nano-banana-2.1":
        from neyrobot_prod.image_parity import nano_image
        return await asyncio.to_thread(nano_image, COMET_API_KEY, COMET_BASE_URL, prompt, img_b64, mime, COMET_IMAGE_EDIT_TIMEOUT_S)
''')
# Canonical-cost mode deliberately ignores environment cost overrides.
# Match the verified Web reserve for the exact direct Flare contract.
cost_marker='IMG_COST_USD = _pricing_cost("IMG_COST_USD", 0.04)'
if source.count(cost_marker)!=1:
    raise RuntimeError("Canonical image cost insertion point changed")
source=source.replace(cost_marker, 'IMG_COST_USD = _pricing_cost("IMG_COST_USD", 0.08 if IMAGES_MODEL == "gpt-image-2.6-flare" and IMAGES_BASE_URL.rstrip("/") == "https://api.openai.com/v1" else 0.04)')
compile(source,str(path),"exec")
path.write_text(source,encoding="utf-8")
