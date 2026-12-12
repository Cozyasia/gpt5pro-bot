from pathlib import Path

path=Path("/app/main.py")
source=path.read_text(encoding="utf-8")
marker="    class CheckoutWebhookApp(tornado.web.Application):"
if source.count(marker)!=1:
    raise RuntimeError("Entitlement route insertion point missing or ambiguous")
source=source.replace(marker,"    from neyrobot_prod.web_entitlements import make_handler\n    EntitlementHandler = make_handler(BOT_TOKEN, is_unlimited)\n\n"+marker)
marker='                (r"/webapp/checkout/?", CheckoutBridgeHandler),'
if source.count(marker)!=1:
    raise RuntimeError("Checkout route insertion point missing or ambiguous")
source=source.replace(marker,marker+'\n                (r"/internal/web-entitlement/?", EntitlementHandler),')
compile(source,str(path),"exec")
path.write_text(source,encoding="utf-8")
