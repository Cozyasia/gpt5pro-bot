"""Classify unspent legacy Web welcome grants without moving credits.

An exact migration candidate requires one canonical grant and only
matched, captured debits. Any other credit provenance is a blocker.
No customer identifiers, remote balances, or transaction keys are emitted.
"""
from sqlalchemy import select
from app.models import AccountIdentity, CreditLedgerEntry, CreditReservation, ReservationState, SharedWalletIntent, User

def plan(db):
    with db.session() as s:
        users=set(s.scalars(select(User.id)).all())
        links={}
        for uid,subject in s.execute(select(AccountIdentity.user_id,AccountIdentity.subject).where(AccountIdentity.provider=="telegram")):
            links.setdefault(uid,[]).append(subject)
        entries={}
        for row in s.scalars(select(CreditLedgerEntry)).all():
            entries.setdefault(row.user_id,[]).append(row)
        reservations={}
        for row in s.scalars(select(CreditReservation)).all():
            reservations.setdefault(row.user_id,[]).append(row)
        unresolved={r.user_id for r in s.scalars(select(SharedWalletIntent).where(SharedWalletIntent.state.in_(["pending","reserved"]))).all()}
        eligible=0
        total=0
        blocked=0
        exhausted=0
        for uid in set(entries)|set(reservations)|unresolved:
            rows=entries.get(uid,[])
            rs=reservations.get(uid,[])
            positive=sum(r.amount for r in rows)>0
            if not positive:
                if sum(r.amount for r in rows)<0 or any(r.state==ReservationState.RESERVED for r in rs) or uid in unresolved:
                    blocked+=1
                else:
                    exhausted+=1
                continue
            linked=links.get(uid,[])
            valid_link=len(linked)==1 and linked[0].isdigit() and 0<int(linked[0])<2**63 and str(int(linked[0]))==linked[0]
            grants=[r for r in rows if r.kind=="welcome"]
            if (uid not in users or not valid_link or uid in unresolved or any(r.state==ReservationState.RESERVED for r in rs)
                or len(grants)!=1 or grants[0].reference_key!=f"welcome:{uid}" or grants[0].amount!=100):
                blocked+=1
                continue
            captured={f"capture:{r.id}":r for r in rs if r.state==ReservationState.CAPTURED}
            seen=set()
            valid=True
            for row in rows:
                if row is grants[0]:
                    continue
                reservation=captured.get(row.reference_key)
                if (reservation is None or row.reference_key in seen or row.task_id!=reservation.task_id
                    or reservation.credits<0 or row.amount!=-reservation.credits
                    or row.kind!=("generation" if reservation.credits else "generation_unlimited")):
                    valid=False
                    break
                seen.add(row.reference_key)
            remaining=sum(r.amount for r in rows)
            if not valid or seen!=set(captured) or not 0<remaining<=100:
                blocked+=1
                continue
            eligible+=1
            total+=remaining
    return {"read_only":True,"eligible_welcome_accounts":eligible,
            "eligible_remaining_welcome_credits":total,"blocked_accounts":blocked,
            "exhausted_or_empty_accounts":exhausted,
            "requires_atomic_transfer_protocol":True,"paid_cutover_ready":False}
