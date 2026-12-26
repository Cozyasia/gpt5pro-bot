from dataclasses import dataclass
import hashlib
import json
from sqlalchemy import select

from app.db import Database
from app.models import AccountIdentity, TaskState, User
from app.providers.documents import DocumentProvider
from app.services.credits import CreditService
from app.services.projects import ProjectService
from app.services.tasks import TaskService


@dataclass(frozen=True)
class TaskResponse:
    task_id: str
    kind: str
    state: str
    project_id: str


class TelegramAppService:
    """Telegram-facing adapter over shared application services."""

    def __init__(self, db: Database):
        self.db = db
        self.documents = DocumentProvider()

    def _resolve_user_id(self, telegram_user_id: int) -> int:
        with self.db.session() as session:
            identity = session.scalar(
                select(AccountIdentity).where(
                    AccountIdentity.provider == "telegram",
                    AccountIdentity.subject == str(telegram_user_id),
                )
            )
            if identity is not None:
                return identity.user_id
            # Legacy bot callers may already pass the internal id. New Telegram
            # login flows always create the identity before invoking this adapter.
            if session.get(User, telegram_user_id) is not None:
                return telegram_user_id
        return telegram_user_id

    def _project(self, user_id: int, project_id: str | None) -> str:
        if project_id:
            ProjectService(self.db).get_project(user_id, project_id)
            return project_id
        projects = ProjectService(self.db).list_projects(user_id)
        if projects:
            return projects[0].id
        return ProjectService(self.db).create_project(user_id, "Telegram Workspace").id

    def _queue(self, telegram_user_id: int, kind: str, payload: dict, project_id: str | None, idempotency_key: str | None = None) -> TaskResponse:
        user_id = self._resolve_user_id(telegram_user_id)
        target_project = self._project(user_id, project_id)
        task = TaskService(self.db).create_task(
            user_id,
            kind,
            {**payload, "project_id": target_project},
            idempotency_key or f"telegram:{telegram_user_id}:{kind}:{hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()}",
        )
        estimate = {"text": 1, "image": 10}.get(kind, 1)
        CreditService(self.db).ensure_welcome(user_id)
        CreditService(self.db).reserve(user_id, task.id, estimate)
        TaskService(self.db).transition(task.id, TaskState.READY_FOR_CONFIRMATION)
        queued = TaskService(self.db).transition(task.id, TaskState.QUEUED)
        return TaskResponse(queued.id, kind, queued.state.value, target_project)

    def handle_text(self, user_id: int, text: str, project_id: str | None = None, idempotency_key: str | None = None) -> TaskResponse:
        return self._queue(user_id, "text", {"prompt": text}, project_id, idempotency_key)

    def handle_document(
        self,
        user_id: int,
        file_bytes: bytes,
        filename: str,
        project_id: str | None = None,
    ) -> TaskResponse:
        extracted = self.documents.extract(filename, file_bytes)
        return self._queue(
            user_id,
            "text",
            {"prompt": "Analyze the uploaded document", "document_text": extracted},
            project_id,
        )

    def handle_image(
        self,
        user_id: int,
        file_bytes: bytes,
        mime: str,
        prompt: str,
        project_id: str | None = None,
    ) -> TaskResponse:
        return self._queue(
            user_id,
            "image",
            {"prompt": prompt, "mime_type": mime, "size_bytes": len(file_bytes)},
            project_id,
        )
