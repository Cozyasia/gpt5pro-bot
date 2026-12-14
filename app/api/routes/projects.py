from datetime import datetime, timezone
from pathlib import Path
import tempfile
import os
from starlette.concurrency import run_in_threadpool
from app.services.durable_media import store, StorageUnavailable

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from pydantic import BaseModel, Field

from app.api.dependencies import get_current_user, get_database
from app.db import Database
from app.models import Asset, User
from app.services.projects import OwnershipError, ProjectService
from app.providers.work_tools import DOC_TYPES, AUDIO_TYPES


router = APIRouter(prefix="/api/v1", tags=["projects"])


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=160)


class AssetCreate(BaseModel):
    filename: str = Field(min_length=1, max_length=255)
    mime_type: str = Field(min_length=1, max_length=120)
    size_bytes: int = Field(ge=1)


@router.post("/projects", status_code=status.HTTP_201_CREATED)
def create_project(
    payload: ProjectCreate,
    user: User = Depends(get_current_user),
    db: Database = Depends(get_database),
):
    project = ProjectService(db).create_project(user.id, payload.name)
    return {"id": project.id, "name": project.name, "created_at": project.created_at}


@router.get("/projects")
def list_projects(
    user: User = Depends(get_current_user),
    db: Database = Depends(get_database),
):
    return [
        {"id": project.id, "name": project.name, "created_at": project.created_at}
        for project in ProjectService(db).list_projects(user.id)
    ]


@router.get("/projects/{project_id}")
def get_project(
    project_id: str,
    user: User = Depends(get_current_user),
    db: Database = Depends(get_database),
):
    try:
        project = ProjectService(db).get_project(user.id, project_id)
    except OwnershipError as exc:
        raise HTTPException(status_code=404, detail="Project not found") from exc
    return {"id": project.id, "name": project.name, "created_at": project.created_at}


@router.post("/projects/{project_id}/assets", status_code=status.HTTP_201_CREATED)
def create_asset(
    project_id: str,
    payload: AssetCreate,
    user: User = Depends(get_current_user),
    db: Database = Depends(get_database),
):
    if payload.size_bytes > 50_000_000:
        raise HTTPException(status_code=413, detail="File exceeds 50 MB limit")
    if payload.mime_type not in {
        "image/png",
        "image/jpeg",
        "image/webp",
        "audio/mpeg",
        "audio/mp3",
        "audio/wav",
        "audio/x-wav",
        "audio/mp4",
        "audio/x-m4a",
        "audio/aac",
        "audio/x-aac",
        "application/pdf",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "text/plain",
    } | set(DOC_TYPES) | AUDIO_TYPES | {"video/mp4"}:
        raise HTTPException(status_code=400, detail="Unsupported file type")
    try:
        ProjectService(db).get_project(user.id, project_id)
    except OwnershipError as exc:
        raise HTTPException(status_code=404, detail="Project not found") from exc
    asset = Asset(
        user_id=user.id,
        project_id=project_id,
        filename=payload.filename,
        mime_type=payload.mime_type,
        size_bytes=payload.size_bytes,
    )
    with db.session() as session:
        session.add(asset)
        session.flush()
    return {
        "id": asset.id,
        "filename": asset.filename,
        "upload_url": f"/api/v1/assets/{asset.id}/upload",
    }


@router.post("/assets/{asset_id}/upload")
async def upload_asset(
    asset_id: str,
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
    db: Database = Depends(get_database),
):
    with db.session() as session:
        asset = session.get(Asset, asset_id)
        if asset is None or asset.user_id != user.id:
            raise HTTPException(status_code=404, detail="Asset not found")
        if file.content_type != asset.mime_type:
            raise HTTPException(status_code=400, detail="Uploaded MIME type does not match metadata")
        target_dir = Path(__import__("os").environ.get("DATA_DIR", "/tmp/neyronix-data")) / "assets" / str(user.id)
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / asset.id
        if asset.uploaded_at:
            raise HTTPException(409,"Этот файл уже загружен. Создайте новый файл.")
        fd,name=tempfile.mkstemp(prefix=".upload-",dir=target_dir)
        temporary=Path(name)
        try:
            size=0
            with os.fdopen(fd,"wb") as handle:
                while chunk := await file.read(1024*1024):
                    size+=len(chunk)
                    if size>50_000_000:
                        raise HTTPException(413,"Файл больше 50 МБ")
                    handle.write(chunk)
            if size!=asset.size_bytes:
                raise HTTPException(400,"Размер файла отличается от заявленного")
            try:
                await run_in_threadpool(lambda:store(temporary,user.id,destination=target))
            except StorageUnavailable as exc:
                raise HTTPException(503,"Хранилище недоступно; файл не принят") from exc
            os.replace(temporary,target)
        finally:
            temporary.unlink(missing_ok=True)
        asset.storage_path = str(target)
        asset.uploaded_at = datetime.now(timezone.utc)
        return {"id": asset.id, "status": "uploaded", "size_bytes": size}
