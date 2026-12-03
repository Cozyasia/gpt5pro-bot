from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field

from app.api.dependencies import get_current_user, get_database
from app.db import Database
from app.models import Asset, TaskState, User
from app.providers.base import ProviderRequest
from app.services.tasks import TaskService
from app.services.credits import CreditService, InsufficientCredits
from app.services.estimates import issue_estimate_token, verify_estimate_token
from app.workers.tasks import run_generation_task


router = APIRouter(prefix="/api/v1", tags=["generations"])


class GenerationRequest(BaseModel):
    kind: str
    payload: dict


class GenerationConfirm(GenerationRequest):
    idempotency_key: str = Field(min_length=1, max_length=160)
    estimated_credits: int = Field(ge=1)
    estimate_token: str = Field(min_length=1)


def get_provider(http_request: Request, kind: str):
    provider = http_request.app.state.providers.get(kind)
    if provider is None:
        raise HTTPException(status_code=400, detail=f"Unsupported generation kind: {kind}")
    return provider


def provider_is_available(provider) -> bool:
    return getattr(provider, "available", getattr(provider, "client", None) and getattr(provider.client, "available", True)) is not False


def validate_assets(db: Database, user: User, payload: dict) -> None:
    asset_ids = payload.get("asset_ids", [])
    if not isinstance(asset_ids, list):
        raise HTTPException(status_code=422, detail="asset_ids must be a list")
    with db.session() as session:
        for asset_id in asset_ids:
            asset = session.get(Asset, asset_id)
            if asset is None or asset.user_id != user.id:
                raise HTTPException(status_code=404, detail="Asset not found")
            if not asset.uploaded_at or not asset.storage_path:
                raise HTTPException(status_code=409, detail=f"Asset {asset_id} is not uploaded")


@router.post("/generations/estimate")
def estimate_generation(
    payload: GenerationRequest,
    http_request: Request,
    user: User = Depends(get_current_user),
    db: Database = Depends(get_database),
):
    validate_assets(db, user, payload.payload)
    provider = get_provider(http_request, payload.kind)
    if not provider_is_available(provider):
        raise HTTPException(status_code=503, detail=f"Provider for {payload.kind} is not configured")
    estimate = provider.estimate_cost(ProviderRequest(payload.kind, payload.payload))
    estimate_token, expires_at = issue_estimate_token(
        user_id=user.id,
        kind=payload.kind,
        payload=payload.payload,
        provider=estimate.provider_name,
        credits=estimate.credits,
        secret=http_request.app.state.token_secret,
    )
    return {"provider": estimate.provider_name, "credits": estimate.credits, "estimate_token": estimate_token, "expires_at": expires_at}


@router.post("/generations/confirm", status_code=status.HTTP_202_ACCEPTED)
def confirm_generation(
    payload: GenerationConfirm,
    http_request: Request,
    background_tasks: BackgroundTasks,
    user: User = Depends(get_current_user),
    db: Database = Depends(get_database),
):
    provider = get_provider(http_request, payload.kind)
    if not provider_is_available(provider):
        raise HTTPException(status_code=503, detail=f"Provider for {payload.kind} is not configured")
    validate_assets(db, user, payload.payload)
    estimate = provider.estimate_cost(ProviderRequest(payload.kind, payload.payload))
    if estimate.credits != payload.estimated_credits:
        raise HTTPException(status_code=409, detail="Credit estimate is stale")
    try:
        verify_estimate_token(
            payload.estimate_token,
            user_id=user.id,
            kind=payload.kind,
            payload=payload.payload,
            provider=estimate.provider_name,
            credits=estimate.credits,
            secret=http_request.app.state.token_secret,
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    service = TaskService(db)
    try:
        task = service.create_task(user.id, payload.kind, payload.payload, payload.idempotency_key)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    is_new = task.state is TaskState.DRAFT
    if not is_new:
        return {"id": task.id, "state": task.state.value, "kind": task.kind}
    try:
        CreditService(db).reserve(user.id, task.id, estimate.credits)
    except InsufficientCredits as exc:
        raise HTTPException(status_code=402, detail="Not enough credits") from exc
    if task.state is TaskState.DRAFT:
        service.transition(task.id, TaskState.READY_FOR_CONFIRMATION)
        task = service.transition(task.id, TaskState.QUEUED)
    if http_request.app.state.run_tasks and is_new:
        background_tasks.add_task(
            run_generation_task,
            task.id,
            db,
            http_request.app.state.providers,
        )
    return {"id": task.id, "state": task.state.value, "kind": task.kind}


@router.get("/tasks")
def list_tasks(user: User = Depends(get_current_user), db: Database = Depends(get_database)):
    return [
        {"id": task.id, "kind": task.kind, "state": task.state.value, "result": task.result, "error": task.error}
        for task in TaskService(db).list_tasks(user.id)
    ]


@router.get("/tasks/{task_id}")
def get_task(
    task_id: str,
    user: User = Depends(get_current_user),
    db: Database = Depends(get_database),
):
    try:
        task = TaskService(db).get_task(task_id, user.id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Task not found") from exc
    return {
        "id": task.id,
        "state": task.state.value,
        "result": task.result,
        "provider": task.provider,
        "error": task.error,
    }


@router.post("/tasks/{task_id}/retry", status_code=status.HTTP_202_ACCEPTED)
def retry_task(
    task_id: str,
    http_request: Request,
    background_tasks: BackgroundTasks,
    user: User = Depends(get_current_user),
    db: Database = Depends(get_database),
):
    try:
        task = TaskService(db).get_task(task_id, user.id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Task not found") from exc
    if task.state is not TaskState.RETRYABLE:
        raise HTTPException(status_code=409, detail="Only retryable tasks can be retried")
    provider = get_provider(http_request, task.kind)
    if not provider_is_available(provider):
        raise HTTPException(status_code=503, detail=f"Provider for {task.kind} is not configured")
    estimate = provider.estimate_cost(ProviderRequest(task.kind, task.payload))
    try:
        CreditService(db).reserve(user.id, task.id, estimate.credits)
        task = TaskService(db).transition(task.id, TaskState.QUEUED)
    except InsufficientCredits as exc:
        raise HTTPException(status_code=402, detail="Not enough credits") from exc
    if http_request.app.state.run_tasks:
        background_tasks.add_task(run_generation_task, task.id, db, http_request.app.state.providers)
    return {"id": task.id, "state": task.state.value, "kind": task.kind}
