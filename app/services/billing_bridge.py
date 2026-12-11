"""Authenticated, exactly-once credit bridge from the Telegram payment worker."""

import hashlib
import hmac
import time

from sqlalchemy import func, select

from app.db import Database
from app.models import (
    AccountIdentity,
    BillingPaymentReceipt,
    CreditAccount,
    CreditLedgerEntry,
    CreditReservation,
    ReservationState,
)


class BillingAccountNotFound(LookupError):
    """The paid Telegram account has not been linked to a WebApp account yet."""


class BillingPaymentConflict(ValueError):
    """A provider payment identifier was reused with different payment terms."""


def sign_bridge_body(secret: str, timestamp: str, body: bytes) -> str:
    message = timestamp.encode("ascii") + b"." + body
    return hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()


def verify_bridge_signature(
    body: bytes,
    timestamp: str,
    signature: str,
    secret: str,
    *,
    now: int | None = None,
    max_skew_s: int = 300,
) -> bool:
    if not secret or len(secret) < 32 or len(signature) != 64:
        return False
    try:
        issued_at = int(timestamp)
    except (TypeError, ValueError):
        return False
    current = int(time.time()) if now is None else int(now)
    if abs(current - issued_at) > max_skew_s:
        return False
    expected = sign_bridge_body(secret, str(issued_at), body)
    return hmac.compare_digest(expected, signature.lower())


def credit_telegram_marketplace_payment(
    db: Database,
    *,
    telegram_user_id: int,
    provider: str,
    payment_id: str,
    credits: int,
    amount_minor: int,
    currency: str,
) -> dict[str, int | bool]:
    provider = str(provider or "").strip().lower()
    payment_id = str(payment_id or "").strip()
    currency = str(currency or "").strip().upper()
    if provider != "yookassa" or not payment_id or len(payment_id) > 160:
        raise ValueError("Invalid payment identity")
    if not isinstance(telegram_user_id, int) or isinstance(telegram_user_id, bool) or telegram_user_id <= 0:
        raise ValueError("Invalid Telegram user")
    if not isinstance(credits, int) or isinstance(credits, bool) or not 0 < credits <= 100_000:
        raise ValueError("Invalid credit amount")
    if not isinstance(amount_minor, int) or isinstance(amount_minor, bool) or not 0 < amount_minor <= 100_000_000:
        raise ValueError("Invalid payment amount")
    if currency != "RUB":
        raise ValueError("Unsupported payment currency")
    expected_rub = {1000: 990, 3000: 2790, 7000: 6290}.get(credits)
    if expected_rub is None or amount_minor != expected_rub * 100:
        raise ValueError("Payment amount does not match the selected credit package")

    with db.session() as session:
        identity = session.scalar(
            select(AccountIdentity).where(
                AccountIdentity.provider == "telegram",
                AccountIdentity.subject == str(telegram_user_id),
            )
        )
        if identity is None:
            raise BillingAccountNotFound("Telegram account is not linked to WebApp")

        user_id = int(identity.user_id)
        receipt = session.scalar(
            select(BillingPaymentReceipt).where(
                BillingPaymentReceipt.provider == provider,
                BillingPaymentReceipt.payment_id == payment_id,
            )
        )
        reference_key = f"marketplace-payment:{provider}:{payment_id}"
        ledger_entry = session.scalar(
            select(CreditLedgerEntry).where(CreditLedgerEntry.reference_key == reference_key)
        )

        if receipt is not None:
            same_terms = (
                receipt.telegram_user_id == telegram_user_id
                and receipt.user_id == user_id
                and receipt.credits == credits
                and receipt.amount_minor == amount_minor
                and receipt.currency == currency
            )
            if not same_terms:
                raise BillingPaymentConflict("Payment ID reused with conflicting terms")
            ledger_entry = session.get(CreditLedgerEntry, receipt.ledger_entry_id)
            duplicate = True
        else:
            if ledger_entry is not None:
                if ledger_entry.user_id != user_id or ledger_entry.amount != credits:
                    raise BillingPaymentConflict("Credit reference reused with conflicting terms")
                duplicate = True
            else:
                account = session.get(CreditAccount, user_id)
                if account is None:
                    session.add(CreditAccount(user_id=user_id))
                    session.flush()
                ledger_entry = CreditLedgerEntry(
                    user_id=user_id,
                    kind="topup",
                    amount=credits,
                    reference_key=reference_key,
                )
                session.add(ledger_entry)
                session.flush()
                duplicate = False

            session.add(
                BillingPaymentReceipt(
                    provider=provider,
                    payment_id=payment_id,
                    telegram_user_id=telegram_user_id,
                    user_id=user_id,
                    credits=credits,
                    amount_minor=amount_minor,
                    currency=currency,
                    ledger_entry_id=ledger_entry.id,
                )
            )
            session.flush()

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
        return {"duplicate": duplicate, "credits": credits, "balance": int(total - reserved)}
