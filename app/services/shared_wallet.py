"""Signed shared wallet client. No generation path uses this until audited cutover."""
import hmac
import json
import re
import secrets
import time
import uuid
import httpx
from sqlalchemy import select
from app.models import AccountIdentity
from app.services.telegram_entitlements import bridge_mac

URL="https://neyronix-bot-staging.onrender.com/internal/web-wallet-tx/"
STATES={"reserved","charged","released","missing","disabled","conflict","insufficient","insufficient_at_capture","entitlement_conflict"}

class WalletUnavailable(RuntimeError):
    """Unknown outcome: query the same transaction, never invent a replacement."""

def call_transaction(token,payload):
    if not token:
        raise WalletUnavailable("Shared wallet unavailable")
    stamp=str(int(time.time()))
    nonce=secrets.token_hex(16)
    raw=json.dumps(payload,separators=(",",":")).encode()
    try:
        r=httpx.post(URL,content=raw,headers={"Content-Type":"application/json",
            "X-Neyronix-Timestamp":stamp,"X-Neyronix-Nonce":nonce,
            "X-Neyronix-Signature":bridge_mac(token,"wallet-tx-request",stamp,nonce,raw)},
            timeout=20,follow_redirects=False,trust_env=False)
        r.raise_for_status()
        if not hmac.compare_digest(r.headers.get("X-Neyronix-Signature",""),bridge_mac(token,"wallet-tx-response",stamp,nonce,r.content)):
            raise ValueError("Invalid wallet signature")
        result=r.json()
        if not isinstance(result,dict) or result.get("ok") is not True:
            raise ValueError("Invalid wallet response")
        return result
    except (httpx.HTTPError,ValueError,TypeError) as exc:
        raise WalletUnavailable("Не удалось подтвердить состояние транзакции. Не повторяйте генерацию.") from exc

def telegram_identity(db,user_id):
    with db.session() as session:
        identity=session.scalar(select(AccountIdentity).where(AccountIdentity.user_id==user_id,AccountIdentity.provider=="telegram"))
        if identity is None or not identity.subject.isdigit():
            raise ValueError("Telegram account not linked")
        uid=int(identity.subject)
        if not 0<uid<2**63:
            raise ValueError("Invalid Telegram identity")
        return uid

def transaction(db,user_id,token,op,task_id,credits,attempt=0):
    if op not in {"reserve","capture","release","status"} or type(credits) is not int or not 0<=credits<=100000 or type(attempt) is not int or not 0<=attempt<=100:
        raise ValueError("Invalid transaction terms")
    task=uuid.UUID(task_id)
    # Same task and attempt always use the same transaction, including transport errors.
    job=uuid.uuid5(task,f"neyronix-wallet-v1:{attempt}").hex
    result=call_transaction(token,{"op":op,"telegram_user_id":telegram_identity(db,user_id),"job":job,"credits":credits})
    if result.get("state") not in STATES:
        raise WalletUnavailable("Unknown transaction state")
    return result["state"]
