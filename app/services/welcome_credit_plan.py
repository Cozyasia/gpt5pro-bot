"""Classify unspent legacy Web welcome grants without moving credits.

An exact migration candidate requires one canonical grant and only
matched, captured debits. Any other credit provenance is a blocker.
No customer identifiers, remote balances, or transaction keys are emitted.
"""
from sqlalchemy import select
from contextlib import nullcontext
from app.models import AccountIdentity, CreditLedgerEntry, CreditReservation, ReservationState, SharedWalletIntent, User

def plan(db, *, _session=None, _candidates=None):
    with (db.session() if _session is None else nullcontext(_session)) as s:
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
        matched_test_refunds=0
        reasons={}
        def block(reason):
            reasons[reason]=reasons.get(reason,0)+1
        for uid in set(entries)|set(reservations)|unresolved:
            rows=entries.get(uid,[])
            rs=reservations.get(uid,[])
            positive=sum(r.amount for r in rows)>0
            if not positive:
                if sum(r.amount for r in rows)<0 or any(r.state==ReservationState.RESERVED for r in rs) or uid in unresolved:
                    blocked+=1
                    block('negative_or_pending')
                else:
                    exhausted+=1
                continue
            linked=links.get(uid,[])
            valid_link=len(linked)==1 and linked[0].isdigit() and 0<int(linked[0])<2**63 and str(int(linked[0]))==linked[0]
            grants=[r for r in rows if r.kind=="welcome"]
            if (uid not in users or not valid_link or uid in unresolved or any(r.state==ReservationState.RESERVED for r in rs)
                or len(grants)!=1 or grants[0].reference_key!=f"welcome:{uid}" or grants[0].amount!=100):
                blocked+=1
                block('grant_identity_or_hold')
                continue
            captured={f"capture:{r.id}":r for r in rs if r.state in {ReservationState.CAPTURED,ReservationState.REFUNDED}}
            # Recognize only the existing exact one-credit text-test refund.
            # Both original debit and compensating credit must match the same
            # refunded reservation and completed task.
            from app.models import GenerationTask, TaskState
            refunds={f"refund:test:{r.id}":r for r in rs if r.state is ReservationState.REFUNDED}
            seen=set()
            valid=True
            local_refunds=0
            for row in rows:
                if row is grants[0]:
                    continue
                if row.reference_key in seen:
                    valid=False
                    break
                reservation=captured.get(row.reference_key)
                if reservation is not None:
                    valid=(row.task_id==reservation.task_id and reservation.credits>=0
                        and row.amount==-reservation.credits
                        and row.kind==("generation" if reservation.credits else "generation_unlimited"))
                else:
                    reservation=refunds.get(row.reference_key)
                    task=s.get(GenerationTask,reservation.task_id) if reservation else None
                    valid=bool(reservation and reservation.credits==1 and row.amount==1 and row.kind=="refund"
                        and row.task_id==reservation.task_id and task and task.user_id==uid
                        and task.kind=="text" and task.state is TaskState.COMPLETED
                        and reservation.release_reason=="Возврат за контрольный тест Mini App"
                        and s.get(SharedWalletIntent,reservation.task_id) is None)
                    if valid:
                        local_refunds+=1
                if not valid:
                    break
                seen.add(row.reference_key)
            remaining=sum(r.amount for r in rows)
            if not valid or seen!=set(captured)|set(refunds) or not 0<remaining<=100:
                blocked+=1
                block('unmatched_ledger_or_refund')
                continue
            matched_test_refunds+=local_refunds
            eligible+=1
            total+=remaining
            if _candidates is not None:
                _candidates.append((uid,int(linked[0]),grants[0].id,remaining))
    return {"read_only":True,"eligible_welcome_accounts":eligible,
            "eligible_remaining_welcome_credits":total,"blocked_accounts":blocked,"blocker_counts":reasons,"matched_test_refunds":matched_test_refunds,
            "exhausted_or_empty_accounts":exhausted,
            "requires_atomic_transfer_protocol":True,"paid_cutover_ready":False}
