import json
from datetime import datetime
from pathlib import Path
from app.services.durable_media import ensure_local
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.dependencies import get_current_user, get_database
from app.db import Database
from app.models import Asset, ChatMessage, Conversation, MedicalProfile, MedicalRecord, TaskState, User
from app.providers.base import ProviderRequest
from app.providers.documents import DocumentProvider
from app.services.credits import CreditService, InsufficientCredits
from app.services.telegram_entitlements import has_unlimited, EntitlementUnavailable
from app.services.projects import ProjectService
from app.services.tasks import TaskService
from app.workers.tasks import run_generation_task


router = APIRouter(prefix="/api/v1/medical", tags=["medical"])

MEDICAL_DISCLAIMER = (
    "Важно: это справочный разбор и подготовка вопросов к врачу, "
    "а не диагноз, медицинское заключение или замена очной консультации."
)
MEDICAL_SYSTEM_PROMPT = (
    "Ты — справочный медицинский помощник NEYRONIX. Анализируй только предоставленные "
    "данные, не ставь диагноз, не назначай лечение и не отменяй назначения врача. "
    "Отвечай на русском понятными разделами: что видно/что означает, ключевые показатели, "
    "что обсудить с врачом, тревожные признаки и какие данные нужны дальше. Для МРТ, КТ, "
    "рентгена и УЗИ обязательно указывай ограничения анализа по изображению и необходимость "
    "официального протокола. В конце обязательно добавь медицинское предупреждение."
)
MEDICAL_PROJECT_NAME = "AI-Медицина"
_DOCUMENT_MIMES = {
    "application/pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "text/plain",
}
_IMAGE_MIMES = {"image/png", "image/jpeg", "image/webp"}


class ProfileUpdate(BaseModel):
    full_name: str = Field(default="", max_length=160)
    birth_date: str = Field(default="", max_length=40)
    blood_type: str = Field(default="", max_length=40)
    allergies: str = Field(default="", max_length=4_000)
    chronic_conditions: str = Field(default="", max_length=4_000)
    medications: str = Field(default="", max_length=4_000)
    notes: str = Field(default="", max_length=8_000)


class ConversationCreate(BaseModel):
    title: str = Field(default="Новая медицинская беседа", min_length=1, max_length=160)


class MessageCreate(BaseModel):
    content: str = Field(min_length=1, max_length=20_000)
    save_to_archive: bool = True
    idempotency_key: str | None = Field(default=None, max_length=160)


class AssetAnalyzeRequest(BaseModel):
    asset_id: str = Field(min_length=1, max_length=36)
    conversation_id: str | None = Field(default=None, max_length=36)
    instruction: str = Field(
        default="Разбери этот медицинский материал простыми словами и подготовь вопросы врачу.",
        max_length=4_000,
    )
    title: str = Field(default="Медицинский разбор", max_length=200)
    save_to_archive: bool = True
    idempotency_key: str | None = Field(default=None, max_length=160)


class RecordCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    record_type: str = Field(default="Заметка", min_length=1, max_length=60)
    summary: str = Field(min_length=1, max_length=50_000)


def _timestamp(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _profile_data(profile: MedicalProfile | None) -> dict:
    if profile is None or not isinstance(profile.data, dict):
        return {
            "full_name": "",
            "birth_date": "",
            "blood_type": "",
            "allergies": "",
            "chronic_conditions": "",
            "medications": "",
            "notes": "",
        }
    return {**_profile_data(None), **profile.data}


def _profile_response(profile: MedicalProfile | None) -> dict:
    return {"data": _profile_data(profile), "updated_at": _timestamp(profile.updated_at if profile else None)}


def _record_response(record: MedicalRecord) -> dict:
    return {
        "id": record.id,
        "title": record.title,
        "record_type": record.record_type,
        "summary": record.summary,
        "source_asset_id": record.source_asset_id,
        "created_at": _timestamp(record.created_at),
    }


def _conversation_response(conversation: Conversation, last_message: ChatMessage | None = None) -> dict:
    return {
        "id": conversation.id,
        "title": conversation.title.removeprefix("Медицина · "),
        "created_at": _timestamp(conversation.created_at),
        "last_message": last_message.content[:180] if last_message else None,
    }


def _ensure_medical_project(db: Database, user_id: int) -> str:
    projects = ProjectService(db).list_projects(user_id)
    for project in projects:
        if project.name == MEDICAL_PROJECT_NAME:
            return project.id
    return ProjectService(db).create_project(user_id, MEDICAL_PROJECT_NAME).id


def _owned_conversation(db: Database, user_id: int, conversation_id: str) -> Conversation:
    with db.session() as session:
        conversation = session.get(Conversation, conversation_id)
        if (
            conversation is None
            or conversation.user_id != user_id
            or not conversation.title.startswith("Медицина ·")
        ):
            raise HTTPException(status_code=404, detail="Medical conversation not found")
        return conversation


def _create_conversation(db: Database, user_id: int, title: str) -> Conversation:
    project_id = _ensure_medical_project(db, user_id)
    conversation = Conversation(
        user_id=user_id,
        project_id=project_id,
        title=f"Медицина · {title.strip() or 'Новая беседа'}"[:160],
    )
    with db.session() as session:
        session.add(conversation)
        session.flush()
    return conversation


def _medical_prompt(db: Database, user_id: int, conversation_id: str, user_content: str) -> str:
    with db.session() as session:
        profile = session.get(MedicalProfile, user_id)
        messages = list(
            session.scalars(
                select(ChatMessage)
                .where(ChatMessage.conversation_id == conversation_id, ChatMessage.user_id == user_id)
                .order_by(ChatMessage.created_at.desc())
                .limit(20)
            )
        )[::-1]
    history = "\n".join(f"{message.role}: {message.content}" for message in messages)
    return (
        f"{MEDICAL_SYSTEM_PROMPT}\n\n"
        f"Медкарта пользователя (может быть неполной): {json.dumps(_profile_data(profile), ensure_ascii=False)}\n\n"
        f"История этой беседы:\n{history}\n\n"
        f"Новый запрос пользователя:\n{user_content}\n\n"
        f"В конце ответа напиши: {MEDICAL_DISCLAIMER}"
    )


def _provider_available(provider) -> bool:
    return getattr(provider, "available", True) is not False


def _run_generation(
    request: Request,
    db: Database,
    user_id: int,
    kind: str,
    payload: dict,
    idempotency_key: str,
):
    provider = request.app.state.providers.get(kind)
    if provider is None or not _provider_available(provider):
        raise HTTPException(status_code=503, detail="Медицинский AI-провайдер не настроен")
    service = TaskService(db)
    try:
        task = service.create_task(user_id, kind, payload, idempotency_key)
        if task.state is not TaskState.DRAFT:
            return service.get_task(task.id, user_id)
        estimate = provider.estimate_cost(ProviderRequest(kind, payload))
        CreditService(db).ensure_welcome(user_id)
        try:
            unlimited=has_unlimited(db,user_id,request.app.state.config.bot_token)
        except EntitlementUnavailable as exc:
            service.discard_unreserved_draft(task.id)
            raise HTTPException(503,str(exc)) from exc
        from app.services.unified_tariffs import effective_price, TariffUnavailable
        try:
            price = effective_price(provider, kind, payload, estimate.credits, unlimited=unlimited)
        except TariffUnavailable as exc:
            service.discard_unreserved_draft(task.id)
            raise HTTPException(503,"Тариф этой операции пока не подтверждён") from exc
        from app.services.shared_wallet import paid_enabled
        if paid_enabled() and not unlimited:
            service.discard_unreserved_draft(task.id)
            raise HTTPException(503,"Платный медицинский сценарий ожидает отдельного подтверждения тарифа.")
        CreditService(db).reserve(user_id, task.id, price, allow_zero=unlimited)
        service.transition(task.id, TaskState.READY_FOR_CONFIRMATION)
        service.transition(task.id, TaskState.QUEUED)
    except InsufficientCredits as exc:
        raise HTTPException(status_code=402, detail="Недостаточно кредитов") from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    run_generation_task(task.id, db, request.app.state.providers)
    return service.get_task(task.id, user_id)


def _assistant_text(result: object) -> str:
    if isinstance(result, str):
        return result
    return json.dumps(result, ensure_ascii=False, indent=2, default=str)


def _save_message(db: Database, user_id: int, conversation_id: str, role: str, content: str) -> ChatMessage:
    with db.session() as session:
        message = ChatMessage(
            user_id=user_id,
            conversation_id=conversation_id,
            role=role,
            content=content[:50_000],
        )
        session.add(message)
        session.flush()
    return message


def _save_record(
    db: Database,
    user_id: int,
    conversation: Conversation,
    title: str,
    summary: str,
    source_asset_id: str | None = None,
    record_type: str = "Разбор",
) -> MedicalRecord:
    record = MedicalRecord(
        user_id=user_id,
        project_id=conversation.project_id,
        source_asset_id=source_asset_id,
        title=title.strip()[:200] or "Медицинский разбор",
        record_type=record_type[:60],
        summary=summary[:50_000],
    )
    with db.session() as session:
        session.add(record)
        session.flush()
    return record


@router.get("/overview")
def get_overview(user: User = Depends(get_current_user), db: Database = Depends(get_database)):
    project_id = _ensure_medical_project(db, user.id)
    with db.session() as session:
        profile = session.get(MedicalProfile, user.id)
        conversations = list(
            session.scalars(
                select(Conversation)
                .where(Conversation.user_id == user.id, Conversation.title.like("Медицина ·%"))
                .order_by(Conversation.created_at.desc())
                .limit(50)
            )
        )
        records = list(
            session.scalars(
                select(MedicalRecord)
                .where(MedicalRecord.user_id == user.id)
                .order_by(MedicalRecord.created_at.desc())
                .limit(50)
            )
        )
        conversation_rows = []
        for conversation in conversations:
            last_message = session.scalar(
                select(ChatMessage)
                .where(ChatMessage.conversation_id == conversation.id)
                .order_by(ChatMessage.created_at.desc())
                .limit(1)
            )
            conversation_rows.append(_conversation_response(conversation, last_message))
    return {
        "project_id": project_id,
        "profile": _profile_response(profile),
        "conversations": conversation_rows,
        "records": [_record_response(record) for record in records],
        "disclaimer": MEDICAL_DISCLAIMER,
    }


@router.put("/profile")
def update_profile(
    payload: ProfileUpdate,
    user: User = Depends(get_current_user),
    db: Database = Depends(get_database),
):
    data = payload.model_dump()
    with db.session() as session:
        profile = session.get(MedicalProfile, user.id)
        if profile is None:
            profile = MedicalProfile(user_id=user.id, data=data)
            session.add(profile)
        else:
            profile.data = data
        session.flush()
        response = _profile_response(profile)
    return response


@router.post("/conversations", status_code=status.HTTP_201_CREATED)
def create_medical_conversation(
    payload: ConversationCreate,
    user: User = Depends(get_current_user),
    db: Database = Depends(get_database),
):
    conversation = _create_conversation(db, user.id, payload.title)
    return _conversation_response(conversation)


@router.get("/conversations/{conversation_id}/messages")
def list_medical_messages(
    conversation_id: str,
    user: User = Depends(get_current_user),
    db: Database = Depends(get_database),
):
    _owned_conversation(db, user.id, conversation_id)
    with db.session() as session:
        messages = list(
            session.scalars(
                select(ChatMessage)
                .where(ChatMessage.conversation_id == conversation_id, ChatMessage.user_id == user.id)
                .order_by(ChatMessage.created_at, ChatMessage.id)
            )
        )
    return [
        {"id": item.id, "role": item.role, "content": item.content, "created_at": _timestamp(item.created_at)}
        for item in messages
    ]


@router.post("/conversations/{conversation_id}/messages", status_code=status.HTTP_201_CREATED)
def send_medical_message(
    conversation_id: str,
    payload: MessageCreate,
    request: Request,
    user: User = Depends(get_current_user),
    db: Database = Depends(get_database),
):
    conversation = _owned_conversation(db, user.id, conversation_id)
    content = payload.content.strip()
    provider = request.app.state.providers.get("text")
    if provider is None or not _provider_available(provider):
        raise HTTPException(status_code=503, detail="Текстовый AI-провайдер не настроен")
    user_message = _save_message(db, user.id, conversation_id, "user", content)
    task = _run_generation(
        request,
        db,
        user.id,
        "text",
        {"prompt": _medical_prompt(db, user.id, conversation_id, content), "project_id": conversation.project_id},
        payload.idempotency_key or f"medical-chat:{conversation_id}:{uuid4()}",
    )
    if task.state is not TaskState.COMPLETED:
        raise HTTPException(status_code=502, detail=task.error or "Не удалось получить медицинский разбор")
    answer = _assistant_text(task.result)
    if "не диагноз" not in answer.lower():
        answer = f"{answer.rstrip()}\n\n⚠️ {MEDICAL_DISCLAIMER}"
    assistant_message = _save_message(db, user.id, conversation_id, "assistant", answer)
    record = None
    if payload.save_to_archive:
        record = _save_record(db, user.id, conversation, "Разбор беседы", answer, record_type="Чат")
    return {
        "task_id": task.id,
        "credits": 1,
        "user_message": {"id": user_message.id, "role": user_message.role, "content": user_message.content},
        "assistant_message": {"id": assistant_message.id, "role": assistant_message.role, "content": assistant_message.content},
        "record": _record_response(record) if record else None,
    }


@router.post("/analyze", status_code=status.HTTP_201_CREATED)
def analyze_medical_asset(
    payload: AssetAnalyzeRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Database = Depends(get_database),
):
    with db.session() as session:
        asset = session.get(Asset, payload.asset_id)
        if asset is None or asset.user_id != user.id:
            raise HTTPException(status_code=404, detail="Medical asset not found")
        if not asset.uploaded_at or not asset.storage_path:
            raise HTTPException(status_code=409, detail="File is not uploaded")
        asset_filename = asset.filename
        asset_mime = asset.mime_type
        asset_path = asset.storage_path
        if not ensure_local(asset_path,user.id):
            raise HTTPException(503,"Исходный файл недоступен")
        project_id = asset.project_id
    if asset_mime not in _DOCUMENT_MIMES | _IMAGE_MIMES:
        raise HTTPException(status_code=400, detail="Unsupported medical file type")
    conversation = _owned_conversation(db, user.id, payload.conversation_id) if payload.conversation_id else _create_conversation(db, user.id, payload.title)
    user_message = _save_message(
        db,
        user.id,
        conversation.id,
        "user",
        f"📎 {asset_filename}\n{payload.instruction.strip()}",
    )
    if asset_mime in _IMAGE_MIMES:
        kind = "medical_image"
        task_payload = {
            "project_id": project_id,
            "image_path": asset_path,
            "mime_type": asset_mime,
            "prompt": f"{MEDICAL_SYSTEM_PROMPT}\n\nЗадача пользователя: {payload.instruction}",
        }
    else:
        try:
            text = DocumentProvider().extract(asset_filename, Path(asset_path).read_bytes())
        except (OSError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=f"Не удалось прочитать медицинский файл: {exc}") from exc
        kind = "text"
        task_payload = {
            "project_id": project_id,
            "prompt": f"{MEDICAL_SYSTEM_PROMPT}\n\nЗадача пользователя: {payload.instruction}\n\nТекст файла:\n{text[:24_000]}",
        }
    task = _run_generation(
        request,
        db,
        user.id,
        kind,
        task_payload,
        payload.idempotency_key or f"medical-asset:{payload.asset_id}:{uuid4()}",
    )
    if task.state is not TaskState.COMPLETED:
        raise HTTPException(status_code=502, detail=task.error or "Не удалось обработать медицинский файл")
    answer = _assistant_text(task.result)
    if "не диагноз" not in answer.lower():
        answer = f"{answer.rstrip()}\n\n⚠️ {MEDICAL_DISCLAIMER}"
    assistant_message = _save_message(db, user.id, conversation.id, "assistant", answer)
    record = None
    if payload.save_to_archive:
        record = _save_record(
            db,
            user.id,
            conversation,
            payload.title,
            answer,
            source_asset_id=payload.asset_id,
            record_type="Файл",
        )
    return {
        "task_id": task.id,
        "user_message": {"id": user_message.id, "role": user_message.role, "content": user_message.content},
        "assistant_message": {"id": assistant_message.id, "role": assistant_message.role, "content": assistant_message.content},
        "record": _record_response(record) if record else None,
    }


@router.post("/records", status_code=status.HTTP_201_CREATED)
def create_medical_record(
    payload: RecordCreate,
    user: User = Depends(get_current_user),
    db: Database = Depends(get_database),
):
    project_id = _ensure_medical_project(db, user.id)
    record = MedicalRecord(
        user_id=user.id,
        project_id=project_id,
        title=payload.title.strip(),
        record_type=payload.record_type.strip(),
        summary=payload.summary.strip(),
    )
    with db.session() as session:
        session.add(record)
        session.flush()
    return _record_response(record)
