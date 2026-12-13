"""Idempotent operator correction of a completed, locally charged test task."""
from sqlalchemy import select, text
from app.models import CreditLedgerEntry, CreditReservation, GenerationTask, ReservationState, SharedWalletIntent, TaskState

def refund_test_credit(db, task_id):
    with db.session() as session:
        if db.engine.dialect.name == "sqlite":
            session.execute(text("BEGIN IMMEDIATE"))
        task = session.get(GenerationTask, task_id)
        if task is None or task.state is not TaskState.COMPLETED or task.kind != "text":
            raise ValueError("Not a completed text test")
        if session.get(SharedWalletIntent, task_id) is not None:
            raise ValueError("Not a local wallet charge")
        reservation = session.scalar(select(CreditReservation).where(CreditReservation.task_id == task_id, CreditReservation.user_id == task.user_id))
        if reservation is None or reservation.credits != 1:
            raise ValueError("Not a one-credit reservation")
        charge = session.scalar(select(CreditLedgerEntry).where(CreditLedgerEntry.reference_key == f"capture:{reservation.id}"))
        if charge is None or charge.user_id != task.user_id or charge.task_id != task_id or charge.amount != -1:
            raise ValueError("No matching capture")
        key = f"refund:test:{reservation.id}"
        existing = session.scalar(select(CreditLedgerEntry).where(CreditLedgerEntry.reference_key == key))
        if existing is not None:
            if existing.amount != 1 or existing.user_id != task.user_id or existing.task_id != task_id or reservation.state is not ReservationState.REFUNDED:
                raise ValueError("Conflicting refund")
            return "already_refunded"
        if reservation.state is not ReservationState.CAPTURED:
            raise ValueError("Reservation not captured")
        session.add(CreditLedgerEntry(user_id=task.user_id, task_id=task_id, kind="refund", amount=1, reference_key=key))
        reservation.state = ReservationState.REFUNDED
        reservation.release_reason = "Возврат за контрольный тест Mini App"
        session.flush()
        return "refunded"
