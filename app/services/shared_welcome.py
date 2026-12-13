"""Durable onboarding delivery for a newly linked Web identity.

The local grant and matching migration debit commit together at registration.
No local spendable welcome balance is created in shared mode. The same remote
receipt table also prevents a second grant via the legacy migration route.
"""
import uuid
from sqlalchemy import select,text
from app.models import WelcomeMigration, CreditLedgerEntry, AccountIdentity
from app.services.shared_wallet import call_transaction, WalletUnavailable, paid_enabled
from app.services.welcome_migration import _validate_receipt

def job_for(grant_id):
    return uuid.uuid5(uuid.UUID(grant_id),"neyronix-welcome-onboarding-v1").hex

def stage_new_grant(session,uid,tg,grant):
    if grant.user_id!=uid or grant.kind!="welcome" or grant.amount!=100 or grant.reference_key!=f"welcome:{uid}":
        raise WalletUnavailable("Invalid welcome grant")
    job=job_for(grant.id)
    session.add(WelcomeMigration(user_id=uid,telegram_user_id=tg,grant_id=grant.id,job=job,credits=100,state="pending"))
    session.add(CreditLedgerEntry(user_id=uid,kind="welcome_migration",amount=-100,reference_key=f"welcome-migration:{job}"))

def ensure_onboarding(db,user_id,token):
    with db.session() as s:
        row=s.get(WelcomeMigration,user_id)
        if row is None or row.job!=job_for(row.grant_id):
            return False
        _validate_receipt(row,s)
        identity=s.scalar(select(AccountIdentity).where(AccountIdentity.user_id==user_id,AccountIdentity.provider=="telegram"))
        if identity is None or identity.subject!=str(row.telegram_user_id) or row.credits!=100:
            raise WalletUnavailable("Onboarding identity changed")
        if row.state=="imported":
            return True
    payload={"telegram_user_id":row.telegram_user_id,"job":row.job,"credits":100}
    state=call_transaction(token,{"op":"welcome-onboarding-status",**payload}).get("state")
    if state=="missing" and paid_enabled():
        health=call_transaction(token,{"op":"health"})
        if health.get("welcome_onboarding_supported") is not True or health.get("writes_enabled") is not True:
            raise WalletUnavailable("Shared welcome delivery disabled")
        state=call_transaction(token,{"op":"welcome-onboarding-import",**payload}).get("state")
    if state!="imported":
        raise WalletUnavailable("Приветственные кредиты ожидают подтверждения")
    with db.session() as s:
        if db.engine.dialect.name=="sqlite":
            s.execute(text("BEGIN IMMEDIATE"))
        current=s.get(WelcomeMigration,user_id)
        _validate_receipt(current,s)
        if current.job!=row.job or current.telegram_user_id!=row.telegram_user_id or current.credits!=100:
            raise WalletUnavailable("Onboarding terms changed")
        current.state="imported"
    return True
