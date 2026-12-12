from pydantic import BaseModel, Field
from fastapi import APIRouter, Depends, HTTPException, Request

from app.api.dependencies import get_current_user, get_database
from app.db import Database
from app.models import CreditReservation, User
from app.services.billing_bridge import (
    BillingAccountNotFound,
    BillingPaymentConflict,
    credit_telegram_marketplace_payment,
    verify_bridge_signature,
)
from app.services.credits import CreditService
from app.services.telegram_entitlements import bridge_enabled, call_bridge, has_unlimited, EntitlementUnavailable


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
    try:
        unlimited=has_unlimited(db,user.id,request.app.state.config.bot_token)
    except EntitlementUnavailable:
        unlimited=None
    return {"credits":CreditService(db).balance(user.id),"unlimited":unlimited,"telegram_entitlements":bridge_enabled()}


@router.get("/entitlement-status")
def entitlement_status(request: Request):
    try:
        ready=call_bridge(request.app.state.config.bot_token,{"op":"health"}).get("version")==1
    except EntitlementUnavailable:
        ready=False
    return {"connected":ready,"enabled":bridge_enabled()}


@router.get("/ledger")
def get_ledger(user: User = Depends(get_current_user), db: Database = Depends(get_database)):
    return [
        {
            "id": entry.id,
            "kind": entry.kind,
            "amount": entry.amount,
            "task_id": entry.task_id,
            "created_at": entry.created_at,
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
    return {
        "currency": "credits",
        "items": {"text": 1, "image": 10},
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
    return [{"id": item.id, "task_id": item.task_id, "credits": item.credits, "state": item.state.value, "release_reason": item.release_reason} for item in reservations]
