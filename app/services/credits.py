from sqlalchemy import func, select, text

from app.db import Database
from app.models import CreditAccount, CreditLedgerEntry, CreditReservation, ReservationState


class InsufficientCredits(ValueError):
    """Raised when available credits cannot cover a reservation."""


class CreditService:
    def __init__(self, db: Database):
        self.db = db

    def add_credits(self, user_id: int, credits: int, reference_key: str) -> CreditLedgerEntry:
        if credits <= 0:
            raise ValueError("Credits must be positive")
        with self.db.session() as session:
            self._ensure_account(session, user_id)
            existing = session.scalar(
                select(CreditLedgerEntry).where(CreditLedgerEntry.reference_key == reference_key)
            )
            if existing is not None:
                if existing.user_id != user_id or existing.amount != credits:
                    raise ValueError("Credit reference reused with conflicting terms")
                return existing
            entry = CreditLedgerEntry(
                user_id=user_id,
                kind="topup" if not reference_key.startswith("welcome:") else "welcome",
                amount=credits,
                reference_key=reference_key,
            )
            session.add(entry)
            session.flush()
            return entry

    def ensure_welcome(self, user_id: int, credits: int = 100) -> None:
        import os
        if os.getenv("WEB_SHARED_WALLET_WRITE_ENABLED","")=="1":
            return
        with self.db.session() as session:
            exists = session.scalar(
                select(CreditLedgerEntry.id).where(CreditLedgerEntry.user_id == user_id)
            )
        if exists is None:
            self.add_credits(user_id, credits, f"welcome:{user_id}")

    def balance(self, user_id: int) -> int:
        with self.db.session() as session:
            total = session.scalar(
                select(func.coalesce(func.sum(CreditLedgerEntry.amount), 0)).where(
                    CreditLedgerEntry.user_id == user_id
                )
            ) or 0
            reserved = session.scalar(
                select(func.coalesce(func.sum(CreditReservation.credits), 0)).where(
                    CreditReservation.user_id == user_id,
                    CreditReservation.state == ReservationState.RESERVED,
                )
            ) or 0
            return int(total - reserved)

    def reserve(self, user_id: int, task_id: str, credits: int, *, allow_zero: bool = False) -> CreditReservation:
        import os
        if credits>0 and os.getenv("WEB_SHARED_WALLET_WRITE_ENABLED","")=="1":
            raise ValueError("Локальные платные списания отключены в режиме единого кошелька")
        if credits < 0 or (credits == 0 and not allow_zero):
            raise ValueError("Reserved credits must be positive unless a verified unlimited tariff applies")
        with self.db.session() as session:
            if self.db.engine.dialect.name == "sqlite":
                session.execute(text("BEGIN IMMEDIATE"))
            self._ensure_account(session, user_id)
            session.execute(
                select(CreditAccount).where(CreditAccount.user_id == user_id).with_for_update()
            ).scalar_one()
            existing = session.scalar(
                select(CreditReservation).where(
                    CreditReservation.user_id == user_id,
                    CreditReservation.task_id == task_id,
                )
            )
            if existing is not None:
                if existing.state is ReservationState.RESERVED:
                    if existing.credits != credits:
                        raise ValueError("Reservation terms changed")
                    return existing
            total = session.scalar(
                select(func.coalesce(func.sum(CreditLedgerEntry.amount), 0)).where(
                    CreditLedgerEntry.user_id == user_id
                )
            ) or 0
            reserved = session.scalar(
                select(func.coalesce(func.sum(CreditReservation.credits), 0)).where(
                    CreditReservation.user_id == user_id,
                    CreditReservation.state == ReservationState.RESERVED,
                )
            ) or 0
            if credits and int(total - reserved) < credits:
                raise InsufficientCredits("Not enough credits")
            if existing is not None:
                if existing.state is ReservationState.RELEASED:
                    existing.credits = credits
                    existing.state = ReservationState.RESERVED
                    existing.release_reason = None
                    session.flush()
                    return existing
                return existing
            reservation = CreditReservation(user_id=user_id, task_id=task_id, credits=credits)
            session.add(reservation)
            session.flush()
            return reservation

    @staticmethod
    def _ensure_account(session, user_id: int) -> CreditAccount:
        account = session.get(CreditAccount, user_id)
        if account is None:
            account = CreditAccount(user_id=user_id)
            session.add(account)
            session.flush()
        return account

    def capture(self, reservation_id: str) -> CreditReservation:
        with self.db.session() as session:
            reservation = session.get(CreditReservation, reservation_id)
            if reservation is None:
                raise KeyError(f"Unknown reservation: {reservation_id}")
            if reservation.state is ReservationState.CAPTURED:
                return reservation
            if reservation.state is not ReservationState.RESERVED:
                raise ValueError(f"Cannot capture {reservation.state.value} reservation")
            session.add(
                CreditLedgerEntry(
                    user_id=reservation.user_id,
                    task_id=reservation.task_id,
                    kind="generation_unlimited" if reservation.credits == 0 else "generation",
                    amount=-reservation.credits,
                    reference_key=f"capture:{reservation.id}",
                )
            )
            reservation.state = ReservationState.CAPTURED
            session.flush()
            return reservation

    def release(self, reservation_id: str, reason: str) -> CreditReservation:
        with self.db.session() as session:
            reservation = session.get(CreditReservation, reservation_id)
            if reservation is None:
                raise KeyError(f"Unknown reservation: {reservation_id}")
            if reservation.state in {ReservationState.RELEASED, ReservationState.REFUNDED}:
                return reservation
            if reservation.state is not ReservationState.RESERVED:
                raise ValueError(f"Cannot release {reservation.state.value} reservation")
            reservation.release_reason = reason[:200]
            reservation.state = ReservationState.RELEASED
            session.flush()
            return reservation

    def reservation_for_task(self, task_id: str) -> CreditReservation | None:
        with self.db.session() as session:
            return session.scalar(
                select(CreditReservation).where(CreditReservation.task_id == task_id)
            )

    def ledger(self, user_id: int) -> list[CreditLedgerEntry]:
        with self.db.session() as session:
            return list(
                session.scalars(
                    select(CreditLedgerEntry)
                    .where(CreditLedgerEntry.user_id == user_id)
                    .order_by(CreditLedgerEntry.created_at.desc())
                )
            )
