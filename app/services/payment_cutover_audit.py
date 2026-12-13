"""Read-only payment reconciliation preflight; never moves funds."""
import hashlib
import hmac
import json
import secrets
import time
import httpx
from sqlalchemy import select, func
from app.models import AccountIdentity, BillingPaymentReceipt, CreditLedgerEntry, CreditReservation, ReservationState, SharedWalletIntent
from app.services.telegram_entitlements import bridge_mac

URL="https://neyronix-bot-staging.onrender.com/internal/web-payment-audit/"

def receipt_digest(token, rows):
    key=hmac.new(token.encode(),b"neyronix-payment-reconcile-v1",hashlib.sha256).digest()
    entries=sorted(hmac.new(key,json.dumps(list(row),ensure_ascii=False,separators=(",",":")).encode(),hashlib.sha256).hexdigest() for row in rows)
    return hashlib.sha256("\n".join(entries).encode()).hexdigest()

def inspect_web(db,token):
    with db.session() as s:
        rows=list(s.execute(select(BillingPaymentReceipt,CreditLedgerEntry).outerjoin(CreditLedgerEntry,CreditLedgerEntry.id==BillingPaymentReceipt.ledger_entry_id)))
        mismatches=0
        linked_pairs=set(s.execute(select(AccountIdentity.user_id,AccountIdentity.subject).where(AccountIdentity.provider=="telegram")))
        for receipt,entry in rows:
            if entry is None or entry.user_id!=receipt.user_id or entry.amount!=receipt.credits or entry.kind!="topup" or entry.reference_key!=f"marketplace-payment:{receipt.provider}:{receipt.payment_id}" or (receipt.user_id,str(receipt.telegram_user_id)) not in linked_pairs:
                mismatches+=1
        linked={uid for uid,subject in linked_pairs}
        known_receipts={r.ledger_entry_id for r,e in rows}
        unmatched_topups=sum(1 for entry_id in s.scalars(select(CreditLedgerEntry.id).where(CreditLedgerEntry.kind=="topup",CreditLedgerEntry.reference_key.like("marketplace-payment:%"))) if entry_id not in known_receipts)
        balances=list(s.execute(select(CreditLedgerEntry.user_id,func.sum(CreditLedgerEntry.amount)).group_by(CreditLedgerEntry.user_id)))
        paid_holds=s.scalar(select(func.count()).select_from(CreditReservation).where(CreditReservation.state==ReservationState.RESERVED,CreditReservation.credits>0))
        pending=s.scalar(select(func.count()).select_from(SharedWalletIntent).where(SharedWalletIntent.state.in_(["pending","reserved"])))
        welcome=s.scalar(select(func.count()).select_from(CreditLedgerEntry).where(CreditLedgerEntry.kind=="welcome"))
        return {"receipt_count":len(rows),"receipt_mismatches":mismatches+unmatched_topups,
                "positive_balances":sum(1 for uid,value in balances if value>0),
                "positive_balance_credits":sum(int(value) for uid,value in balances if value>0),
                "positive_unlinked_balances":sum(1 for uid,value in balances if value>0 and uid not in linked),
                "negative_balances":sum(1 for uid,value in balances if value<0),
                "welcome_grants":int(welcome),"paid_reservations":int(paid_holds),"unsettled_shared_wallet":int(pending),
                "receipt_digest":receipt_digest(token,((r.provider,r.payment_id,r.telegram_user_id,r.credits,r.amount_minor,r.currency) for r,e in rows))}

def fetch_bot(token):
    stamp=str(int(time.time()))
    nonce=secrets.token_hex(16)
    raw=b'{"op":"audit"}'
    r=httpx.post(URL,content=raw,headers={"Content-Type":"application/json","X-Neyronix-Timestamp":stamp,"X-Neyronix-Nonce":nonce,
        "X-Neyronix-Signature":bridge_mac(token,"payment-audit-request",stamp,nonce,raw)},timeout=12,follow_redirects=False,trust_env=False)
    r.raise_for_status()
    if len(r.content)>20000 or not hmac.compare_digest(r.headers.get("X-Neyronix-Signature",""),bridge_mac(token,"payment-audit-response",stamp,nonce,r.content)):
        raise ValueError("Invalid payment audit response")
    data=r.json()
    if not isinstance(data,dict) or data.get("ok") is not True or data.get("version")!=1:
        raise ValueError("Invalid payment audit")
    return data

def reconcile(web,bot):
    match=web["receipt_count"]==bot["outbox"]["delivered"] and hmac.compare_digest(web["receipt_digest"],bot["delivered_digest"])
    blockers=[]
    if not match or web["receipt_mismatches"]: blockers.append("receipt_mismatch")
    if bot["overlap_processed"]: blockers.append("possible_double_credit")
    if any(bot["outbox"][k] for k in ("awaiting_payment","paid_pending_delivery","other")): blockers.append("pending_payment")
    if web["paid_reservations"] or web["unsettled_shared_wallet"] or bot["paid_reservations"]: blockers.append("active_reservations")
    if web["positive_balances"]: blockers.append("legacy_web_balance_requires_migration")
    if web["negative_balances"] or web["positive_unlinked_balances"]: blockers.append("account_reconciliation")
    return {"receipts_match":match,"web":{k:v for k,v in web.items() if k!="receipt_digest"},"telegram":{k:v for k,v in bot.items() if k not in {"delivered_digest","ok","version"}},
            "blockers":blockers,"read_only":True,"paid_cutover_ready":False}

def run(db,token):
    return reconcile(inspect_web(db,token),fetch_bot(token))
