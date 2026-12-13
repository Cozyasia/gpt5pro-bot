import hashlib
import json
from datetime import timedelta, timezone

from sqlalchemy import select, update

from app.db import Database
from app.models import CreditReservation, GenerationTask, SharedWalletIntent, TaskState, utcnow


_ALLOWED_TRANSITIONS: dict[TaskState, set[TaskState]] = {
    TaskState.DRAFT: {
        TaskState.AWAITING_INPUT,
        TaskState.READY_FOR_CONFIRMATION,
        TaskState.QUEUED,
        TaskState.CANCELLED,
    },
    TaskState.AWAITING_INPUT: {TaskState.READY_FOR_CONFIRMATION, TaskState.CANCELLED},
    TaskState.READY_FOR_CONFIRMATION: {TaskState.QUEUED, TaskState.CANCELLED},
    TaskState.QUEUED: {TaskState.RUNNING, TaskState.CANCELLED, TaskState.FAILED, TaskState.RETRYABLE},
    TaskState.RUNNING: {
        TaskState.PARTIAL_SUCCESS,
        TaskState.ASSEMBLING,
        TaskState.COMPLETED,
        TaskState.FAILED,
        TaskState.RETRYABLE,
    },
    TaskState.PARTIAL_SUCCESS: {TaskState.ASSEMBLING, TaskState.FAILED, TaskState.RETRYABLE},
    TaskState.ASSEMBLING: {TaskState.COMPLETED, TaskState.FAILED, TaskState.RETRYABLE},
    TaskState.FAILED: {TaskState.RETRYABLE, TaskState.REFUNDED},
    TaskState.RETRYABLE: {TaskState.QUEUED, TaskState.CANCELLED},
    TaskState.COMPLETED: set(),
    TaskState.REFUNDED: set(),
    TaskState.CANCELLED: set(),
}


def as_utc(value):
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def provider_task_recovery_stale_seconds(task: GenerationTask) -> int:
    payload = task.payload if isinstance(task.payload, dict) else {}
    progress = payload.get("provider_progress")
    status = str(progress.get("status") or "").casefold() if isinstance(progress, dict) else ""
    if status in {"completed", "downloading"}:
        return 600
    if status in {"downloaded", "voiceover"}:
        return 480
    if status == "assembling":
        return 300
    return 120


def marketplace_video_recovery_stale_seconds(task: GenerationTask) -> int:
    """Backward-compatible name for the Marketplace video recovery policy."""
    return provider_task_recovery_stale_seconds(task)


class TaskService:
    def __init__(self, db: Database):
        self.db = db

    def create_task(
        self,
        user_id: int,
        kind: str,
        payload: dict,
        idempotency_key: str,
    ) -> GenerationTask:
        if not kind.strip():
            raise ValueError("Task kind is required")
        if not idempotency_key.strip():
            raise ValueError("Idempotency key is required")
        fingerprint = hashlib.sha256(
            json.dumps({"kind": kind.strip(), "payload": payload}, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        with self.db.session() as session:
            existing = session.scalar(
                select(GenerationTask).where(
                    GenerationTask.user_id == user_id,
                    GenerationTask.idempotency_key == idempotency_key,
                )
            )
            if existing is not None:
                if existing.request_fingerprint != fingerprint:
                    raise ValueError("Idempotency key was already used for a different request")
                return existing
            task = GenerationTask(
                user_id=user_id,
                project_id=payload.get("project_id"),
                kind=kind.strip(),
                payload=payload,
                request_fingerprint=fingerprint,
                idempotency_key=idempotency_key.strip(),
            )
            session.add(task)
            session.flush()
            return task

    def discard_unreserved_draft(self, task_id: str) -> bool:
        """Remove a draft when payment cannot be reserved, leaving no phantom task."""
        with self.db.session() as session:
            task = session.get(GenerationTask, task_id)
            if task is None or task.state is not TaskState.DRAFT:
                return False
            reservation = session.scalar(
                select(CreditReservation).where(CreditReservation.task_id == task_id)
            )
            if reservation is not None or session.get(SharedWalletIntent,task_id) is not None:
                return False
            session.delete(task)
            session.flush()
            return True

    def claim(self, task_id: str) -> GenerationTask | None:
        with self.db.session() as session:
            result = session.execute(
                update(GenerationTask)
                .where(GenerationTask.id == task_id, GenerationTask.state == TaskState.QUEUED)
                .values(state=TaskState.RUNNING, error=None)
            )
            if result.rowcount != 1:
                return None
            return session.get(GenerationTask, task_id)

    def claim_stale_running(self, task_id: str) -> GenerationTask | None:
        """Atomically hand an abandoned provider poll to a new worker."""
        with self.db.session() as session:
            task = session.scalar(
                select(GenerationTask)
                .where(GenerationTask.id == task_id)
                .with_for_update()
            )
            if task is None or task.state is not TaskState.RUNNING:
                return None
            if task.updated_at is None:
                return None
            payload = task.payload if isinstance(task.payload, dict) else {}
            progress = payload.get("provider_progress")
            if not isinstance(progress, dict) or not str(progress.get("provider_task_id") or "").strip():
                return None
            stale_before = utcnow() - timedelta(seconds=provider_task_recovery_stale_seconds(task))
            if as_utc(task.updated_at) > stale_before:
                return None
            result=session.execute(update(GenerationTask).where(GenerationTask.id==task_id, GenerationTask.state==TaskState.RUNNING, GenerationTask.updated_at==task.updated_at).values(updated_at=utcnow()))
            if result.rowcount!=1:
                return None
            session.refresh(task)
            return task

    def transition(
        self,
        task_id: str,
        state: TaskState,
        error: str | None = None,
    ) -> GenerationTask:
        with self.db.session() as session:
            task = session.get(GenerationTask, task_id)
            if task is None:
                raise KeyError(f"Unknown task: {task_id}")
            if state not in _ALLOWED_TRANSITIONS[task.state]:
                raise ValueError(f"Cannot transition {task.state.value} to {state.value}")
            task.state = state
            task.error = error
            session.flush()
            return task

    def get_task(self, task_id: str, user_id: int | None = None) -> GenerationTask:
        with self.db.session() as session:
            task = session.get(GenerationTask, task_id)
            if task is None or (user_id is not None and task.user_id != user_id):
                raise KeyError(f"Unknown task: {task_id}")
            return task

    def complete(self, task_id: str, result: object, provider: str) -> GenerationTask:
        with self.db.session() as session:
            task = session.get(GenerationTask, task_id)
            if task is None:
                raise KeyError(f"Unknown task: {task_id}")
            if TaskState.COMPLETED not in _ALLOWED_TRANSITIONS[task.state]:
                raise ValueError(f"Cannot complete task from {task.state.value}")
            task.state = TaskState.COMPLETED
            task.result = result
            task.provider = provider
            task.error = None
            session.flush()
            return task

    def retryable(self, task_id: str, error: str, provider: str) -> GenerationTask:
        with self.db.session() as session:
            task = session.get(GenerationTask, task_id)
            if task is None:
                raise KeyError(f"Unknown task: {task_id}")
            if TaskState.RETRYABLE not in _ALLOWED_TRANSITIONS[task.state]:
                raise ValueError(f"Cannot mark task retryable from {task.state.value}")
            task.state = TaskState.RETRYABLE
            task.error = error[:500]
            task.provider = provider
            session.flush()
            return task

    def list_tasks(self, user_id: int, limit: int = 20) -> list[GenerationTask]:
        with self.db.session() as session:
            return list(
                session.scalars(
                    select(GenerationTask)
                    .where(GenerationTask.user_id == user_id)
                    .order_by(GenerationTask.created_at.desc())
                    .limit(limit)
                )
            )
