"""Opt-in local debit / remote receipt protocol for the verified owner grant.

Never run from a startup hook or public HTTP route. The operator must first
enable the matching receiving service and reconcile paid routing separately.
No automatic rollback after ambiguous transport; recover using the same job.
"""
import os
import uuid
from sqlalchemy import select, text
from app.models import WelcomeMigration, CreditLedgerEntry, GenerationTask, TaskState
from app.services.welcome_credit_plan import plan
from app.services.shared_wallet import call_transaction, WalletUnavailable
from app.services.telegram_entitlements import has_owner_unlimited

def _payload(row,op):
    return {"op":op,"telegram_user_id":row.telegram_user_id,"job":row.job,"credits":row.credits}

def _validate_receipt(row,session):
    debit=session.scalar(select(CreditLedgerEntry).where(CreditLedgerEntry.reference_key==f"welcome-migration:{row.job}"))
    if debit is None or debit.user_id!=row.user_id or debit.amount!=-row.credits or debit.kind!="welcome_migration":
        raise WalletUnavailable("Missing or conflicting local migration debit")
    if row.state not in {"pending","imported"}:
        raise WalletUnavailable("Invalid migration state")

def prepare(db,user_id,token):
    if os.getenv("WEB_WELCOME_MIGRATION_ENABLED")!="1":
        raise WalletUnavailable("Welcome migration disabled")
    if db.engine.dialect.name!="sqlite":
        raise WalletUnavailable("SQLite migration contract required")
    if not has_owner_unlimited(db,user_id,token):
        raise WalletUnavailable("Only verified unlimited owner is eligible for initial migration")
    health=call_transaction(token,{"op":"health"})
    if health.get("welcome_import_supported") is not True or health.get("welcome_import_enabled") is not True:
        raise WalletUnavailable("Remote migration disabled")
    with db.session() as s:
        s.execute(text("BEGIN IMMEDIATE"))
        existing=s.get(WelcomeMigration,user_id)
        if existing:
            _validate_receipt(existing,s)
            return existing
        candidates=[]
        report=plan(db,_session=s,_candidates=candidates)
        if report["blocked_accounts"] or len(candidates)!=1 or candidates[0][0]!=user_id:
            raise WalletUnavailable("Exact owner migration candidate not confirmed")
        if s.scalar(select(GenerationTask.id).where(GenerationTask.user_id==user_id,GenerationTask.state.in_([
            TaskState.QUEUED,TaskState.RUNNING,TaskState.PARTIAL_SUCCESS,TaskState.ASSEMBLING])).limit(1)) is not None:
            raise WalletUnavailable("Generation still active")
        uid,tg,grant,credits=candidates[0]
        job=uuid.uuid5(uuid.UUID(grant),"neyronix-welcome-migration-v1").hex
        row=WelcomeMigration(user_id=uid,telegram_user_id=tg,grant_id=grant,job=job,credits=credits,state="pending")
        s.add(row)
        s.add(CreditLedgerEntry(user_id=uid,kind="welcome_migration",amount=-credits,reference_key=f"welcome-migration:{job}"))
        s.flush()
        return row

def migrate(db,user_id,token):
    row=prepare(db,user_id,token)
    # Status is always checked first, including recovery after a lost response.
    status=call_transaction(token,_payload(row,"welcome-status")).get("state")
    if status=="missing" and row.state=="pending":
        status=call_transaction(token,_payload(row,"welcome-import")).get("state")
    if status!="imported":
        raise WalletUnavailable("Migration awaiting reconciliation; retain the same transaction")
    with db.session() as s:
        s.execute(text("BEGIN IMMEDIATE"))
        current=s.get(WelcomeMigration,user_id)
        _validate_receipt(current,s)
        if current.job!=row.job or current.telegram_user_id!=row.telegram_user_id or current.credits!=row.credits:
            raise WalletUnavailable("Migration terms changed")
        current.state="imported"
    return {"state":"imported","credits":row.credits}
