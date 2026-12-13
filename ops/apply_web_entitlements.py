from pathlib import Path

path=Path("/app/main.py")
source=path.read_text(encoding="utf-8")
marker="    class CheckoutWebhookApp(tornado.web.Application):"
if source.count(marker)!=1:
    raise RuntimeError("Entitlement route insertion point missing or ambiguous")
source=source.replace(marker,"    from neyrobot_prod.web_entitlements import make_handler\n    EntitlementHandler = make_handler(BOT_TOKEN, is_unlimited, OWNER_ID)\n    from neyrobot_prod.web_avatar_bridge import make_handler as make_avatar_handler\n    AvatarRelayHandler = make_avatar_handler(BOT_TOKEN, OWNER_ID, is_unlimited, DB_PATH)\n    from neyrobot_prod.web_character_bridge import make_handler as make_character_handler\n    CharacterRelayHandler = make_character_handler(BOT_TOKEN, OWNER_ID, is_unlimited, DB_PATH, globals())\n    from neyrobot_prod.web_media_store import make_handler as make_media_handler\n    WebMediaHandler = make_media_handler(BOT_TOKEN)\n    from neyrobot_prod.web_wallet_audit import make_handler as make_wallet_audit_handler\n    WebWalletAuditHandler = make_wallet_audit_handler(BOT_TOKEN, DB_PATH, _usd_to_credits)\n\n"+marker)
marker='                (r"/webapp/checkout/?", CheckoutBridgeHandler),'
if source.count(marker)!=1:
    raise RuntimeError("Checkout route insertion point missing or ambiguous")
source=source.replace(marker,marker+'\n                (r"/internal/web-entitlement/?", EntitlementHandler),\n                (r"/internal/web-avatar/?", AvatarRelayHandler),\n                (r"/internal/web-character/?", CharacterRelayHandler),\n                (r"/internal/web-media/(?P<key>.+)", WebMediaHandler),\n                (r"/internal/web-wallet-audit/?", WebWalletAuditHandler),')
compile(source,str(path),"exec")
path.write_text(source,encoding="utf-8")
