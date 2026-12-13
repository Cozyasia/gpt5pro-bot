from pydantic import BaseModel, Field
from fastapi import APIRouter, Depends, HTTPException, Request

from app.api.dependencies import get_current_user, get_database
from app.db import Database
from app.models import CreditReservation, User, AccountIdentity, SharedWalletIntent
from app.services.billing_bridge import (
    BillingAccountNotFound,
    BillingPaymentConflict,
    credit_telegram_marketplace_payment,
    verify_bridge_signature,
)
from app.services.credits import CreditService
from app.services.telegram_entitlements import bridge_enabled, call_bridge, has_unlimited, account_entitlement, EntitlementUnavailable


router = APIRouter(prefix="/api/v1/billing", tags=["billing"])

MARKETPLACE_TOPUP_PACKAGES = [
    {"credits": 1000, "amount_rub": 990},
    {"credits": 3000, "amount_rub": 2790},
    {"credits": 7000, "amount_rub": 6290},
]


class MarketplaceTopupEvent(BaseModel):
    telegram_user_id: int = Field(gt=0)
    provider: str
    payment_id: str = Field(min_length=1, max_length=160)
    credits: int = Field(gt=0, le=100_000)
    amount_minor: int = Field(gt=0, le=100_000_000)
    currency: str


@router.get("/balance")
def get_balance(request: Request, user: User = Depends(get_current_user), db: Database = Depends(get_database)):
    from sqlalchemy import select
    with db.session() as session:
        identity=session.scalar(select(AccountIdentity).where(AccountIdentity.user_id==user.id, AccountIdentity.provider=="telegram"))
        linked={"telegram_user_id":identity.subject,"telegram_username":identity.username} if identity else {}
    try:
        entitlement=account_entitlement(db,user.id,request.app.state.config.bot_token)
        unlimited=entitlement["unlimited"]
        owner=entitlement.get("owner") is True
        pilot=entitlement.get("pilot") is True or owner
    except EntitlementUnavailable:
        unlimited=None
        owner=None
        pilot=None
    from app.services.shared_wallet import paid_enabled, _assert_clean_local, WalletUnavailable
    balance=CreditService(db).balance(user.id)
    wallet_mode="local"
    if paid_enabled():
        try:
            from app.services.wallet_audit import compare
            from app.services.shared_welcome import ensure_onboarding
            ensure_onboarding(db,user.id,request.app.state.config.bot_token)
            with db.session() as session:
                _assert_clean_local(session,user.id)
            snapshot=compare(db,user.id,request.app.state.config.bot_token)
            if snapshot["web_available"]!=0:
                raise WalletUnavailable("Local balance changed")
            balance=snapshot["telegram_available"]
            wallet_mode="shared"
        except Exception as exc:
            raise HTTPException(503,"Единый баланс ожидает сверки") from exc
    return {"credits":balance,"unlimited":unlimited,"owner":owner,"pilot":pilot,"telegram_entitlements":bridge_enabled(),"wallet_mode":wallet_mode,**linked}


from functools import lru_cache


@lru_cache(maxsize=1)
def _unlimited_smoke():
    from app.models import User, TaskState
    from app.services.tasks import TaskService
    from app.workers.tasks import _settle_success, _settle_failure
    from app.services.estimates import issue_estimate_token, verify_estimate_token
    db=Database("sqlite:///:memory:")
    try:
        db.create_all()
        with db.session() as session:
            user=User()
            session.add(user)
            session.flush()
            uid=user.id
        credit=CreditService(db)
        credit.add_credits(uid,100,"test:balance")
        service=TaskService(db)
        def new_task(key):
            task=service.create_task(uid,"text",{},key)
            service.transition(task.id,TaskState.QUEUED)
            return task
        zero=new_task("test:unlimited")
        try:
            credit.reserve(uid,zero.id,0)
            rejected=False
        except ValueError:
            rejected=True
        reserve=credit.reserve(uid,zero.id,0,allow_zero=True)
        same=credit.reserve(uid,zero.id,0,allow_zero=True)
        service.claim(zero.id)
        _settle_success(db,zero.id,{"text":"ok"},"test")
        _settle_success(db,zero.id,{"text":"ok"},"test")
        unchanged=credit.balance(uid)==100
        entries=[e for e in credit.ledger(uid) if e.task_id==zero.id]
        paid=new_task("test:paid")
        credit.reserve(uid,paid.id,12)
        held=credit.balance(uid)==88
        service.claim(paid.id)
        _settle_success(db,paid.id,{"text":"ok"},"test")
        paid_ok=credit.balance(uid)==88
        failed=new_task("test:failure")
        credit.reserve(uid,failed.id,8)
        service.claim(failed.id)
        _settle_failure(db,failed.id,"test failure","test")
        released=credit.balance(uid)==88
        terms=dict(user_id=uid,kind="text",payload={},provider="test",credits=0,secret="test-only-secret")
        token,_=issue_estimate_token(**terms)
        verify_estimate_token(token,**terms)
        try:
            verify_estimate_token(token,**{**terms,"credits":12})
            stale=False
        except ValueError:
            stale=True
        return {"zero_without_entitlement_rejected":rejected,"unlimited_no_debit":unchanged,
                "idempotent_capture":reserve.id==same.id and len(entries)==1 and entries[0].amount==0,
                "paid_debit":held and paid_ok,"failure_release":released,"quote_change_rejected":stale}
    except Exception:
        return {"self_test":False}
    finally:
        db.dispose()


@router.get("/entitlement-status")
def entitlement_status(request: Request):
    try:
        ready=call_bridge(request.app.state.config.bot_token,{"op":"health"}).get("version")==1
    except EntitlementUnavailable:
        ready=False
    return {"connected":ready,"enabled":bridge_enabled(),"checks":_unlimited_smoke()}


@router.get("/ledger")
def get_ledger(user: User = Depends(get_current_user), db: Database = Depends(get_database)):
    from sqlalchemy import select
    with db.session() as session:
        charged={i.task_id:i.credits for i in session.scalars(select(SharedWalletIntent).where(
            SharedWalletIntent.user_id==user.id, SharedWalletIntent.state=="charged"))}
    return [
        {
            "id": entry.id,
            "kind": "generation" if entry.kind=="generation_shared" else entry.kind,
            "amount": -charged[entry.task_id] if entry.kind=="generation_shared" and entry.task_id in charged else entry.amount,
            "task_id": entry.task_id,
            "created_at": entry.created_at,
            "wallet": "shared" if entry.kind=="generation_shared" else "local",
        }
        for entry in CreditService(db).ledger(user.id)
    ]


@router.get("/pricing")
def get_pricing(request: Request):
    bridge_secret = getattr(request.app.state.config, "billing_bridge_secret", "")
    topups_enabled = len(bridge_secret or "") >= 32
    bot_username = str(getattr(request.app.state.config, "bot_username", "neyronixbot") or "neyronixbot").lstrip("@")
    if not bot_username.replace("_", "").isalnum():
        bot_username = "neyronixbot"
    packages = [
        {**item, "start_parameter": f"pay_marketplace_{item['credits']}"}
        for item in MARKETPLACE_TOPUP_PACKAGES
    ]
    from app.services.model_catalog import get_model_definition
    prices = {}
    for key, model_id in (("text","gpt-chat"),("image","openai-images")):
        item = get_model_definition(model_id).public(request.app.state.providers)
        if item["web_enabled"] and type(item["credits"]) is int:
            prices[key] = item["credits"]
    return {
        "currency": "credits",
        "items": prices,
        "note": "Final cost is confirmed before generation.",
        "marketplace_topups_enabled": topups_enabled,
        "bot_username": bot_username,
        "topup_packages": packages if topups_enabled else [],
    }


@router.post("/internal/marketplace-topups")
async def receive_marketplace_topup(request: Request, db: Database = Depends(get_database)):
    secret = getattr(request.app.state.config, "billing_bridge_secret", "")
    if len(secret or "") < 32:
        raise HTTPException(status_code=503, detail="Marketplace payment bridge is not configured")
    body = await request.body()
    if len(body) > 4096:
        raise HTTPException(status_code=413, detail="Payment event is too large")
    timestamp = request.headers.get("X-Neyronix-Timestamp", "")
    signature = request.headers.get("X-Neyronix-Signature", "")
    if not verify_bridge_signature(body, timestamp, signature, secret):
        raise HTTPException(status_code=401, detail="Invalid payment bridge signature")
    try:
        event = MarketplaceTopupEvent.model_validate_json(body)
    except Exception as exc:
        raise HTTPException(status_code=422, detail="Invalid payment event") from exc
    try:
        result = credit_telegram_marketplace_payment(
            db,
            telegram_user_id=event.telegram_user_id,
            provider=event.provider,
            payment_id=event.payment_id,
            credits=event.credits,
            amount_minor=event.amount_minor,
            currency=event.currency,
        )
    except BillingAccountNotFound as exc:
        raise HTTPException(status_code=409, detail="Telegram account is not linked to Marketplace") from exc
    except BillingPaymentConflict as exc:
        raise HTTPException(status_code=409, detail="Payment ID was reused with different terms") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    result["ok"] = True
    return result


@router.get("/reservations")
def get_reservations(user: User = Depends(get_current_user), db: Database = Depends(get_database)):
    with db.session() as session:
        reservations = list(session.query(CreditReservation).filter(CreditReservation.user_id == user.id).order_by(CreditReservation.created_at.desc()).limit(50))
        from sqlalchemy import select
        shared={i.task_id:i.credits for i in session.scalars(select(SharedWalletIntent).where(SharedWalletIntent.user_id==user.id))}
    return [{"id": item.id, "task_id": item.task_id, "credits": shared.get(item.task_id,item.credits), "state": item.state.value, "release_reason": item.release_reason} for item in reservations]


@router.get("/wallet-audit-status")
def wallet_audit_status(request: Request):
    from app.services.wallet_audit import call_audit
    try:
        ready=call_audit(request.app.state.config.bot_token,{"op":"health"}).get("read_only") is True
    except Exception:
        ready=False
    return {"connected":ready,"read_only":True,"unified":False}


@router.get("/wallet-audit")
def wallet_audit(request: Request,user: User=Depends(get_current_user),db: Database=Depends(get_database)):
    from app.services.wallet_audit import compare
    try:
        return compare(db,user.id,request.app.state.config.bot_token)
    except Exception as exc:
        raise HTTPException(503,"Сравнение балансов временно недоступно") from exc


@router.get("/shared-wallet-status")
def shared_wallet_status(request: Request):
    from app.services.shared_wallet import call_transaction, pilot_enabled
    try:
        result=call_transaction(request.app.state.config.bot_token,{"op":"health"})
        return {"connected":result.get("version")==1,"writes_enabled":result.get("writes_enabled") is True,"generation_integration":True,"owner_pilot":pilot_enabled() and result.get("owner_pilot") is True}
    except Exception:
        return {"connected":False,"writes_enabled":False,"generation_integration":True,"owner_pilot":False}


@router.get("/pricing-audit")
def pricing_audit(request: Request):
    from app.services.pricing_audit import audit, fetch_snapshot
    try:
        snapshot=fetch_snapshot(request.app.state.config.bot_token)
        return audit(snapshot,MARKETPLACE_TOPUP_PACKAGES,request.app.state.providers)
    except Exception:
        return {"connected":False,"paid_cutover_ready":False,"read_only":True}


@router.get("/payment-reconciliation-status")
def payment_reconciliation_status(request: Request, user: User = Depends(get_current_user), db: Database = Depends(get_database)):
    """Owner-only readiness booleans; never returns receipts or customer data."""
    from app.services.payment_reconciliation import audit
    token = request.app.state.config.bot_token
    try:
        entitlement = account_entitlement(db, user.id, token)
    except EntitlementUnavailable as exc:
        raise HTTPException(503, "Entitlement check unavailable") from exc
    if entitlement.get("owner") is not True:
        raise HTTPException(403, "Owner access required")
    try:
        return audit(db, token)
    except Exception:
        return {"connected": False, "read_only": True, "payment_reconciliation_clear": False, "paid_cutover_ready": False}


@router.get("/composite-tariff-status")
def composite_tariff_status(request: Request):
    """Public scenario readiness and retail candidates, no provider costs or user data."""
    from app.services.composite_tariff_audit import report
    try:
        return report(request.app.state.providers)
    except Exception:
        return {"read_only":True,"paid_cutover_ready":False,"scenarios":[]}


@router.get("/image-tariff-status")
def image_tariff_status(request: Request):
    from app.services.image_tariff_audit import report
    try:
        return report(request.app.state.providers)
    except Exception:
        return {"read_only":True,"paid_cutover_ready":False,"scenarios":[]}
