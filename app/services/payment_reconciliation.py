"""Read-only cross-service payment reconciliation. Never moves or credits money."""
import hashlib
import hmac
import json
import secrets
import time

import httpx
from sqlalchemy import select, func
from app.models import BillingPaymentReceipt, CreditLedgerEntry, CreditReservation, ReservationState
from app.services.telegram_entitlements import bridge_mac

URL = "https://neyronix-bot-staging.onrender.com/internal/web-payment-audit/"
OUTBOX_KEYS = {"delivered", "paid_pending_delivery", "awaiting_payment", "failed", "other"}

def receipt_digest(token, rows):
    key = hmac.new(token.encode(), b"neyronix-payment-reconcile-v1", hashlib.sha256).digest()
    entries = sorted(hmac.new(key, json.dumps(list(row), ensure_ascii=False, separators=(",", ":")).encode(), hashlib.sha256).hexdigest() for row in rows)
    return hashlib.sha256("\n".join(entries).encode()).hexdigest()

def fetch_snapshot(token):
    if not token:
        raise ValueError("Missing payment relay credentials")
    stamp = str(int(time.time()))
    nonce = secrets.token_hex(16)
    raw = b'{"op":"audit"}'
    response = httpx.post(URL, content=raw, headers={
        "Content-Type": "application/json",
        "X-Neyronix-Timestamp": stamp,
        "X-Neyronix-Nonce": nonce,
        "X-Neyronix-Signature": bridge_mac(token, "payment-audit-request", stamp, nonce, raw),
    }, timeout=8, follow_redirects=False, trust_env=False)
    response.raise_for_status()
    if len(response.content) > 16000 or not hmac.compare_digest(
        response.headers.get("X-Neyronix-Signature", ""),
        bridge_mac(token, "payment-audit-response", stamp, nonce, response.content)
    ):
        raise ValueError("Invalid payment audit response")
    return response.json()

def nonnegative(value):
    return type(value) is int and value >= 0

def compare(snapshot, rows, token, *, invalid_ledger, web_paid_reservations):
    if not isinstance(snapshot, dict) or snapshot.get("ok") is not True or snapshot.get("version") != 1:
        raise ValueError("Invalid audit snapshot")
    outbox = snapshot.get("outbox")
    if not isinstance(outbox, dict) or set(outbox) != OUTBOX_KEYS or not all(nonnegative(x) for x in outbox.values()):
        raise ValueError("Invalid outbox counters")
    if not all(nonnegative(x) for x in (snapshot.get("overlap_processed"), snapshot.get("paid_reservations"), invalid_ledger, web_paid_reservations)):
        raise ValueError("Invalid payment counters")
    digest = snapshot.get("delivered_digest")
    if not isinstance(digest, str) or len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
        raise ValueError("Invalid receipt digest")
    rows = list(rows)
    checks = {
        "receipt_count_matches": len(rows) == outbox["delivered"],
        "receipt_terms_match": hmac.compare_digest(receipt_digest(token, rows), digest),
        "web_ledger_matches": invalid_ledger == 0,
        "no_duplicate_delivery_overlap": snapshot["overlap_processed"] == 0,
        "no_unresolved_outbox": all(outbox[k] == 0 for k in ("paid_pending_delivery", "awaiting_payment", "failed", "other")),
        "no_active_paid_reservations": snapshot["paid_reservations"] == 0 and web_paid_reservations == 0,
    }
    # This gate covers payment reconciliation only; never authorizes paid generation.
    return {"connected": True, "read_only": True, "checks": checks,
            "payment_reconciliation_clear": all(checks.values()),
            "paid_cutover_ready": False}

def audit(db, token):
    snapshot = fetch_snapshot(token)
    with db.session() as session:
        receipts = session.execute(select(BillingPaymentReceipt, CreditLedgerEntry).outerjoin(
            CreditLedgerEntry, CreditLedgerEntry.id == BillingPaymentReceipt.ledger_entry_id
        )).all()
        rows = []
        invalid = 0
        for receipt, ledger in receipts:
            rows.append((receipt.provider, receipt.payment_id, receipt.telegram_user_id,
                         receipt.credits, receipt.amount_minor, receipt.currency))
            expected = f"marketplace-payment:{receipt.provider}:{receipt.payment_id}"
            if ledger is None or ledger.user_id != receipt.user_id or ledger.kind != "topup" or ledger.amount != receipt.credits or ledger.reference_key != expected:
                invalid += 1
        # A payment ledger entry without a receipt is also a reconciliation blocker.
        orphan = session.scalar(select(func.count()).select_from(CreditLedgerEntry).where(
            CreditLedgerEntry.reference_key.like("marketplace-payment:%"),
            ~select(BillingPaymentReceipt.id).where(BillingPaymentReceipt.ledger_entry_id == CreditLedgerEntry.id).exists()
        )) or 0
        holds = session.scalar(select(func.count()).select_from(CreditReservation).where(
            CreditReservation.state == ReservationState.RESERVED, CreditReservation.credits > 0
        )) or 0
    return compare(snapshot, rows, token, invalid_ledger=invalid + orphan, web_paid_reservations=holds)
