from app.db import Database
from app.models import CreditLedgerEntry, CreditReservation, GenerationTask, ReservationState, TaskState
from app.providers.base import ProviderAdapter, ProviderRequest
from app.services.tasks import TaskService
from sqlalchemy import select


def run_generation_task(
    task_id: str,
    db: Database,
    providers: dict[str, ProviderAdapter],
) -> None:
    service = TaskService(db)
    task = service.claim(task_id)
    if task is None:
        return
    model_id = str(task.payload.get("model_id") or "")
    provider = providers.get(f"comet_{task.kind}") if model_id.startswith("comet:") else None
    provider = provider or providers.get(task.kind)
    if provider is None:
        _settle_failure(db, task.id, f"No provider for task kind: {task.kind}", "unavailable")
        return
    try:
        result = provider.create(ProviderRequest(kind=task.kind, payload=task.payload))
    except Exception as exc:
        _settle_failure(db, task.id, str(exc), provider.capabilities().provider_name)
        return
    _settle_success(db, task.id, result.output, provider.capabilities().provider_name)


def _settle_success(db: Database, task_id: str, output: object, provider_name: str) -> None:
    with db.session() as session:
        task = session.get(GenerationTask, task_id)
        if task is None or task.state is not TaskState.RUNNING:
            return
        task.state = TaskState.COMPLETED
        task.result = output
        task.provider = provider_name
        task.error = None
        reservation = session.scalar(select(CreditReservation).where(CreditReservation.task_id == task_id))
        if reservation is not None and reservation.state is ReservationState.RESERVED:
            session.add(CreditLedgerEntry(user_id=reservation.user_id, task_id=task_id, kind="generation", amount=-reservation.credits, reference_key=f"capture:{reservation.id}"))
            reservation.state = ReservationState.CAPTURED


def _settle_failure(db: Database, task_id: str, error: str, provider_name: str) -> None:
    with db.session() as session:
        task = session.get(GenerationTask, task_id)
        if task is None or task.state is not TaskState.RUNNING:
            return
        task.state = TaskState.RETRYABLE
        task.error = error[:500]
        task.provider = provider_name
        reservation = session.scalar(select(CreditReservation).where(CreditReservation.task_id == task_id))
        if reservation is not None and reservation.state is ReservationState.RESERVED:
            reservation.release_reason = error[:200]
            reservation.state = ReservationState.RELEASED
