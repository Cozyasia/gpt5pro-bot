"""Read-only comparison of web and Telegram wallets; no balance migration."""
import hmac
import json
import secrets
import time
import httpx
from sqlalchemy import select
from app.models import AccountIdentity
from app.services.telegram_entitlements import bridge_mac
from app.services.credits import CreditService

URL="https://neyronix-bot-staging.onrender.com/internal/web-wallet-audit/"

def call_audit(token,payload):
    if not token:
        raise RuntimeError("Wallet audit not configured")
    stamp=str(int(time.time()))
    nonce=secrets.token_hex(16)
    raw=json.dumps(payload,separators=(",",":")).encode()
    response=httpx.post(URL,content=raw,headers={"Content-Type":"application/json",
        "X-Neyronix-Timestamp":stamp,"X-Neyronix-Nonce":nonce,
        "X-Neyronix-Signature":bridge_mac(token,"wallet-audit-request",stamp,nonce,raw)},
        timeout=8,follow_redirects=False,trust_env=False)
    response.raise_for_status()
    if not hmac.compare_digest(response.headers.get("X-Neyronix-Signature",""),bridge_mac(token,"wallet-audit-response",stamp,nonce,response.content)):
        raise ValueError("Invalid wallet response signature")
    data=response.json()
    if data.get("ok") is not True or data.get("read_only") is not True or data.get("version")!=1:
        raise ValueError("Invalid wallet response")
    return data

def compare(db,user_id,token):
    with db.session() as session:
        identity=session.scalar(select(AccountIdentity).where(AccountIdentity.user_id==user_id,AccountIdentity.provider=="telegram"))
        if identity is None or not identity.subject.isdigit():
            raise ValueError("Telegram identity not linked")
        telegram_id=int(identity.subject)
    remote=call_audit(token,{"telegram_user_id":telegram_id})
    if type(remote.get("credits")) is not int or remote["credits"]<0:
        raise ValueError("Invalid balance")
    return {"telegram_available":remote["credits"],"telegram_reserved":remote["reserved_credits"],
            "web_available":CreditService(db).balance(user_id),"unified":False,"read_only":True}
