"""Read-only local wallet migration inventory; no money movement or account identifiers."""
from sqlalchemy import select
from app.models import User, AccountIdentity, CreditLedgerEntry, CreditReservation, ReservationState, SharedWalletIntent

def inventory(db):
    with db.session() as s:
        users=set(s.scalars(select(User.id)).all())
        identities=s.execute(select(AccountIdentity.user_id,AccountIdentity.subject).where(AccountIdentity.provider=="telegram")).all()
        linked={}
        malformed=0
        for uid,subject in identities:
            if uid not in users or not isinstance(subject,str) or not subject.isdigit() or not 0<int(subject)<2**63:
                malformed+=1
                continue
            linked[uid]=linked.get(uid,0)+1
        totals={}
        welcome={}
        topups={}
        orphan=0
        for uid,kind,amount in s.execute(select(CreditLedgerEntry.user_id,CreditLedgerEntry.kind,CreditLedgerEntry.amount)):
            if uid not in users:
                orphan+=1
            totals[uid]=totals.get(uid,0)+amount
            if kind=="welcome":
                welcome[uid]=welcome.get(uid,0)+amount
            if kind=="topup":
                topups[uid]=topups.get(uid,0)+amount
        held={}
        for uid,amount in s.execute(select(CreditReservation.user_id,CreditReservation.credits).where(CreditReservation.state==ReservationState.RESERVED)):
            held[uid]=held.get(uid,0)+amount
        unresolved=s.scalars(select(SharedWalletIntent).where(SharedWalletIntent.state.in_(["pending","reserved"]))).all()
    accounts=set(totals)|set(held)
    available={u:totals.get(u,0)-held.get(u,0) for u in accounts}
    checks={
        "all_positive_balances_linked":all(linked.get(u)==1 for u,v in available.items() if v>0),
        "no_ambiguous_telegram_links":not malformed and all(n==1 for n in linked.values()),
        "no_orphan_ledger":orphan==0,
        "no_negative_available_balances":all(v>=0 for v in available.values()),
        "no_active_paid_local_holds":not any(v>0 for v in held.values()),
        "no_unresolved_shared_intents":not unresolved,
        # Welcome grants and purchased credits need explicit reconciliation;
        # summing local and remote balances is NOT a valid migration.
        "no_unclassified_positive_local_balances":not any(v>0 for v in available.values()),
    }
    return {"read_only":True,"checks":checks,"counts":{
        "linked_accounts":len(linked),
        "positive_local_accounts":sum(v>0 for v in available.values()),
        "positive_unlinked_accounts":sum(v>0 and linked.get(u)!=1 for u,v in available.items()),
        "accounts_with_welcome_grants":sum(v>0 for v in welcome.values()),
        "accounts_with_topups":sum(v>0 for v in topups.values()),
        "unresolved_shared_intents":len(unresolved)
    },"local_inventory_clear":all(checks.values()),"paid_cutover_ready":False}
