"""Signed shared wallet client. No generation path uses this until audited cutover."""
import hmac
import os
import json
import re
import secrets
import time
import uuid
import httpx
from sqlalchemy import select
from app.models import AccountIdentity, SharedWalletIntent, GenerationTask, TaskState, CreditReservation, ReservationState, CreditAccount, WelcomeMigration, CreditLedgerEntry
from app.services.telegram_entitlements import has_pilot_unlimited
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
    return transaction_for_identity(telegram_identity(db,user_id),token,op,task_id,credits,attempt)

def transaction_for_identity(uid,token,op,task_id,credits,attempt=0):
    task=uuid.UUID(task_id)
    # Same task and attempt always use the same transaction, including transport errors.
    job=uuid.uuid5(task,f"neyronix-wallet-v1:{attempt}").hex
    result=call_transaction(token,{"op":op,"telegram_user_id":uid,"job":job,"credits":credits})
    if result.get("state") not in STATES:
        raise WalletUnavailable("Unknown transaction state")
    return result["state"]


def pilot_enabled():
    return os.getenv("WEB_SHARED_WALLET_OWNER_PILOT","")=="1"

def get_intent(db,task_id):
    with db.session() as session:
        return session.get(SharedWalletIntent,task_id)

def paid_enabled():
    return os.getenv("WEB_SHARED_WALLET_WRITE_ENABLED","")=="1"

def _assert_clean_local(session,user_id):
    from sqlalchemy import func
    total=session.scalar(select(func.coalesce(func.sum(CreditLedgerEntry.amount),0)).where(CreditLedgerEntry.user_id==user_id))
    pending=session.scalar(select(CreditReservation.id).where(CreditReservation.user_id==user_id,CreditReservation.state==ReservationState.RESERVED,CreditReservation.credits>0).limit(1))
    migration=session.get(WelcomeMigration,user_id)
    if total!=0 or pending is not None or (migration is not None and migration.state!="imported"):
        raise WalletUnavailable("Локальный баланс ожидает сверки. Единый кошелёк пока недоступен.")

def reserve_paid(db,user_id,token,task_id,credits,unlimited):
    """Use one durable transaction, never silently fall back to local credits."""
    existing=get_intent(db,task_id)
    if existing is None and (not paid_enabled() or unlimited or credits==0):
        return False
    if existing is not None and existing.credits==0:
        return False
    if unlimited or type(credits) is not int or not 1<=credits<=100000:
        raise WalletUnavailable("Wallet terms changed")
    if existing is None:
        from app.services.shared_welcome import ensure_onboarding
        ensure_onboarding(db,user_id,token)
        health=call_transaction(token,{"op":"health"})
        if health.get("writes_enabled") is not True:
            raise WalletUnavailable("Единый кошелёк ещё не активирован")
        uid=telegram_identity(db,user_id)
        from sqlalchemy import text
        with db.session() as session:
            if db.engine.dialect.name!="sqlite":
                raise WalletUnavailable("SQLite wallet contract required")
            session.execute(text("BEGIN IMMEDIATE"))
            _assert_clean_local(session,user_id)
            task=session.get(GenerationTask,task_id)
            if task is None or task.user_id!=user_id or task.state is not TaskState.DRAFT:
                raise WalletUnavailable("Task is not eligible")
            prior=session.scalar(select(CreditReservation).where(CreditReservation.task_id==task_id))
            if prior is not None:
                raise WalletUnavailable("Existing local reservation")
            intent=session.get(SharedWalletIntent,task_id)
            if intent is None:
                intent=SharedWalletIntent(task_id=task_id,user_id=user_id,telegram_user_id=uid,credits=credits,state="pending")
                session.add(intent)
                session.flush()
            existing=intent
    if existing.user_id!=user_id or existing.credits!=credits or existing.state not in {"pending","reserved"}:
        raise WalletUnavailable("Wallet terms changed")
    result=transaction_for_identity(existing.telegram_user_id,token,"reserve",task_id,credits)
    if result=="insufficient":
        from app.services.credits import InsufficientCredits
        raise InsufficientCredits("Недостаточно кредитов в едином кошельке")
    if result!="reserved":
        raise WalletUnavailable("Не подтверждён резерв единого кошелька: "+result)
    with db.session() as session:
        intent=session.get(SharedWalletIntent,task_id)
        if intent.state not in {"pending","reserved"}:
            raise WalletUnavailable("Wallet already settled")
        intent.state="reserved"
    return True


def reserve_owner_pilot(db,user_id,token,task_id,credits,unlimited):
    """Pilot only: zero credit, immutable owner, no paid wallet migration."""
    if reserve_paid(db,user_id,token,task_id,credits,unlimited):
        return True
    existing=get_intent(db,task_id)
    if existing is None:
        if not pilot_enabled() or credits!=0 or not unlimited:
            return False
        if not has_pilot_unlimited(db,user_id,token):
            return False
        uid=telegram_identity(db,user_id)
        from sqlalchemy import text
        with db.session() as session:
            if db.engine.dialect.name=="sqlite":
                session.execute(text("BEGIN IMMEDIATE"))
            task=session.get(GenerationTask,task_id)
            if task is None or task.user_id!=user_id or task.state is not TaskState.DRAFT:
                raise WalletUnavailable("Task is not eligible for reservation")
            intent=session.get(SharedWalletIntent,task_id)
            if intent is None:
                intent=SharedWalletIntent(task_id=task_id,user_id=user_id,telegram_user_id=uid,credits=0,state="pending")
                session.add(intent)
                session.flush()
            existing=intent
    if existing.user_id!=user_id or existing.credits!=credits or credits!=0 or not unlimited:
        raise WalletUnavailable("Wallet terms changed")
    result=transaction_for_identity(existing.telegram_user_id,token,"reserve",task_id,credits)
    if result!="reserved":
        raise WalletUnavailable("Не подтверждён резерв единого кошелька: "+result)
    with db.session() as session:
        intent=session.get(SharedWalletIntent,task_id)
        if intent.state not in {"pending","reserved"}:
            raise WalletUnavailable("Wallet already settled")
        intent.state="reserved"
    return True

def settle_intent(db,task_id,success,token=None):
    """Retry same remote transaction after ambiguous transport; never fall back to another wallet."""
    intent=get_intent(db,task_id)
    if intent is None:
        return False
    desired="charged" if success else "released"
    if intent.state==desired:
        return True
    if intent.state not in {"pending","reserved"}:
        raise WalletUnavailable("Conflicting settlement state")
    token=token or os.getenv("BOT_TOKEN") or os.getenv("TELEGRAM_BOT_TOKEN") or ""
    result=transaction_for_identity(intent.telegram_user_id,token,"capture" if success else "release",task_id,intent.credits)
    if result!=desired:
        raise WalletUnavailable("Операция кошелька ожидает сверки: "+result)
    with db.session() as session:
        row=session.get(SharedWalletIntent,task_id)
        if row.state not in {"pending","reserved",desired}:
            raise WalletUnavailable("Conflicting settlement")
        row.state=desired
    return True


def queue_owner_task(db,task_id,user_id):
    """Atomically queue a confirmed owner reservation and record a local zero audit."""
    from sqlalchemy import text
    with db.session() as session:
        if db.engine.dialect.name=="sqlite":
            session.execute(text("BEGIN IMMEDIATE"))
        task=session.get(GenerationTask,task_id)
        intent=session.get(SharedWalletIntent,task_id)
        if task is None or task.user_id!=user_id or intent is None or intent.user_id!=user_id or intent.credits<0:
            raise WalletUnavailable("Invalid shared wallet intent")
        if task.state is not TaskState.DRAFT:
            return task
        if intent.state!="reserved":
            raise WalletUnavailable("Wallet reservation not confirmed")
        if session.get(CreditAccount,user_id) is None:
            session.add(CreditAccount(user_id=user_id))
        marker=session.scalar(select(CreditReservation).where(CreditReservation.task_id==task_id, CreditReservation.user_id==user_id))
        if marker is None:
            session.add(CreditReservation(user_id=user_id,task_id=task_id,credits=0,state=ReservationState.RESERVED))
        elif marker.credits!=0 or marker.state is not ReservationState.RESERVED:
            raise WalletUnavailable("Conflicting local reservation")
        task.state=TaskState.QUEUED
        task.error=None
        session.flush()
        return task
