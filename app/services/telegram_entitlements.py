"""Read the Telegram account's entitlement from the bot, not client claims."""
import hashlib
import hmac
import json
import os
import secrets
import time

import httpx
from sqlalchemy import select
from app.models import AccountIdentity

BOT_BRIDGE_URL="https://neyronix-bot-staging.onrender.com/internal/web-entitlement"


class EntitlementUnavailable(RuntimeError):
    pass


def bridge_mac(token,direction,timestamp,nonce,body):
    key=hmac.new(token.encode(),b"neyronix-entitlement-v1",hashlib.sha256).digest()
    message=direction.encode()+b"."+timestamp.encode()+b"."+nonce.encode()+b"."+body
    return hmac.new(key,message,hashlib.sha256).hexdigest()


def bridge_enabled():
    return os.getenv("WEB_TELEGRAM_ENTITLEMENTS_ENABLED","").strip().lower() in {"1","true","yes","on"}


def call_bridge(token,payload):
    if not token:
        raise EntitlementUnavailable("Не настроена проверка тарифа Telegram")
    stamp=str(int(time.time()))
    nonce=secrets.token_hex(16)
    body=json.dumps(payload,separators=(",",":")).encode()
    try:
        r=httpx.post(BOT_BRIDGE_URL,content=body,headers={"Content-Type":"application/json",
            "X-Neyronix-Timestamp":stamp,"X-Neyronix-Nonce":nonce,
            "X-Neyronix-Signature":bridge_mac(token,"request",stamp,nonce,body)},
            timeout=8,follow_redirects=False,trust_env=False)
        r.raise_for_status()
        sig=r.headers.get("X-Neyronix-Signature","")
        if not hmac.compare_digest(sig,bridge_mac(token,"response",stamp,nonce,r.content)):
            raise ValueError("invalid signature")
        result=r.json()
        if not isinstance(result,dict) or result.get("ok") is not True:
            raise ValueError("invalid result")
        return result
    except (httpx.HTTPError,ValueError,TypeError) as exc:
        raise EntitlementUnavailable("Не удалось подтвердить тариф Telegram. Генерация не запущена.") from exc


def account_entitlement(db,user_id,token):
    if not bridge_enabled():
        return {"unlimited":False,"owner":False}
    with db.session() as session:
        identity=session.scalar(select(AccountIdentity).where(AccountIdentity.user_id==user_id,AccountIdentity.provider=="telegram"))
        if identity is None or not identity.subject.isdigit():
            raise EntitlementUnavailable("Аккаунт Telegram не связан")
        telegram_id=int(identity.subject)
    result=call_bridge(token,{"telegram_user_id":telegram_id})
    if type(result.get("unlimited")) is not bool:
        raise EntitlementUnavailable("Не удалось подтвердить тариф Telegram")
    return result


def has_unlimited(db,user_id,token):
    return account_entitlement(db,user_id,token)["unlimited"]


def has_owner_unlimited(db,user_id,token):
    result=account_entitlement(db,user_id,token)
    return result.get("owner") is True and result.get("unlimited") is True


def has_pilot_unlimited(db,user_id,token):
    result=account_entitlement(db,user_id,token)
    return result.get("unlimited") is True and (result.get("pilot") is True or result.get("owner") is True)
