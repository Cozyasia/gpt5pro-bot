from fastapi import APIRouter, Depends

from app.api.dependencies import get_current_user, get_database
from app.db import Database
from app.models import CreditReservation, User
from app.services.credits import CreditService


router = APIRouter(prefix="/api/v1/billing", tags=["billing"])


@router.get("/balance")
def get_balance(user: User = Depends(get_current_user), db: Database = Depends(get_database)):
    return {"credits": CreditService(db).balance(user.id)}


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
def get_pricing():
    return {
        "currency": "credits",
        "items": {"text": 1, "image": 10},
        "note": "Final cost is confirmed before generation.",
    }


@router.get("/reservations")
def get_reservations(user: User = Depends(get_current_user), db: Database = Depends(get_database)):
    with db.session() as session:
        reservations = list(session.query(CreditReservation).filter(CreditReservation.user_id == user.id).order_by(CreditReservation.created_at.desc()).limit(50))
    return [{"id": item.id, "task_id": item.task_id, "credits": item.credits, "state": item.state.value, "release_reason": item.release_reason} for item in reservations]
