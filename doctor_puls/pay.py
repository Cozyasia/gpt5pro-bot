"""Telegram Stars, ЮKassa и CryptoBot. Счёт сохраняется до выдачи ссылки, сумма сверяется, начисление один раз."""
import os
from decimal import Decimal
import httpx

env = os.environ.get
# Цены меняются здесь. stars: разработчик получает $0.013 за звезду, поэтому звёзд примерно столько же, сколько рублей
ITEMS = {
    "c100": {"title": "100 кредитов", "credits": 100, "rub": 99, "stars": 90},
    "c300": {"title": "300 кредитов", "credits": 300, "rub": 279, "stars": 260},
    "c1000": {"title": "1000 кредитов", "credits": 1000, "rub": 890, "stars": 830},
    "plus": {"title": "Плюс на 30 дней", "credits": 500, "rub": 390, "stars": 360, "plan": "plus"},
    "pro": {"title": "Про на 30 дней", "credits": 1000, "rub": 790, "stars": 730, "plan": "pro"},
}
YOO = "https://api.yookassa.ru/v3/payments"
CRYPTO = env("CRYPTO_PAY_API_URL", "https://pay.crypt.bot/api")

TG_ALL = env("TG_PAY", "all") != "stars"      # решение владельца: в Telegram все три способа. DOCTOR_TG_PAY=stars оставит только звёзды, как требует Telegram
def yoo_on(): return bool(env("YOO_SHOP_ID") and env("YOO_SECRET_KEY"))
def crypto_on(): return bool(env("CRYPTO_PAY_API_TOKEN"))
def _auth(): return (env("YOO_SHOP_ID"), env("YOO_SECRET_KEY"))
def _head(): return {"Crypto-Pay-API-Token": env("CRYPTO_PAY_API_TOKEN")}

def stars_order(store, uid, item):
    """-> номер счёта и поля для send_invoice / create_invoice_link."""
    from telegram import LabeledPrice
    it = ITEMS[item]; oid = store.new_order(uid, item, 0, "stars", it["stars"]); store.bind(oid, oid)
    return oid, dict(title=it["title"], description=f"{it['credits']} кредитов" + (" и медкарта на 30 дней, без автопродления" if it.get("plan") else ", не сгорают"), payload=oid, provider_token="", currency="XTR", prices=[LabeledPrice(it["title"], it["stars"])])
def stars_bad(o, uid, currency, amount):
    if not o or o["provider"] != "stars" or currency != "XTR" or amount != o["stars"]: return "Счёт не найден. Создайте новый в боте."
    if o["uid"] != uid: return "Этот счёт создан для другого человека. Откройте бота и создайте свой."
    return ""

async def create(store, uid, item, provider, back_url):
    it = ITEMS[item]; oid = store.new_order(uid, item, it["rub"], provider)
    async with httpx.AsyncClient(timeout=30) as h:
        if provider == "yoo":
            amount = {"value": f"{it['rub']}.00", "currency": "RUB"}
            body = {"amount": amount, "capture": True, "description": f"Доктор Пульс: {it['title']}", "metadata": {"order": oid},
                    "confirmation": {"type": "redirect", "return_url": back_url}}
            if env("YOO_RECEIPT_EMAIL"):
                body["receipt"] = {"customer": {"email": env("YOO_RECEIPT_EMAIL")}, "items": [{"description": it["title"], "quantity": "1.00", "amount": amount,
                    "vat_code": int(env("YOO_VAT_CODE", "1")), "payment_mode": "full_payment", "payment_subject": "service"}]}
            r = await h.post(YOO, auth=_auth(), headers={"Idempotence-Key": oid}, json=body); r.raise_for_status(); d = r.json()
            store.bind(oid, d["id"]); return oid, d["confirmation"]["confirmation_url"]
        r = await h.post(CRYPTO + "/createInvoice", headers=_head(), json={"currency_type": "fiat", "fiat": "RUB", "amount": str(it["rub"]),
            "description": f"Доктор Пульс: {it['title']}", "payload": oid, "expires_in": 86400})
        r.raise_for_status(); d = r.json()
        if not d.get("ok"): raise RuntimeError("crypto invoice")
        d = d["result"]; store.bind(oid, d["invoice_id"]); return oid, d.get("bot_invoice_url") or d["pay_url"]

async def check(store, oid):
    """paid_now | paid | pending | canceled"""
    o = store.order(oid)
    if not o or o["status"] in ("new",): return "pending"
    if o["status"] == "paid": return "paid"
    if o["provider"] == "stars": return "canceled" if o["status"] in ("canceled", "refunded") else "pending"      # об оплате сообщает сам Telegram
    async with httpx.AsyncClient(timeout=20) as h:
        if o["provider"] == "yoo":
            r = await h.get(f"{YOO}/{o['ext_id']}", auth=_auth()); r.raise_for_status(); d = r.json()
            state, amt, cur, ref = d["status"], d["amount"]["value"], d["amount"]["currency"], (d.get("metadata") or {}).get("order")
            ok, dead = state == "succeeded", state == "canceled"
        else:
            r = await h.get(CRYPTO + "/getInvoices", headers=_head(), params={"invoice_ids": o["ext_id"]}); r.raise_for_status()
            d = next(x for x in r.json()["result"]["items"] if str(x["invoice_id"]) == o["ext_id"])
            amt, cur, ref = d["amount"], d.get("fiat"), d.get("payload"); ok, dead = d["status"] == "paid", d["status"] == "expired"
    if ok:
        if Decimal(str(amt)) != Decimal(o["rub"]) or cur != "RUB" or ref != oid: raise ValueError("payment mismatch")
        return "paid_now" if store.paid(oid, ITEMS) else "paid"
    if dead: store.cancel(oid); return "canceled"
    return "pending"
