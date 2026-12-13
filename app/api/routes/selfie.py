import os
from pathlib import Path
from app.services.durable_media import ensure_local

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse

from app.api.dependencies import get_current_user, get_database
from app.db import Database
from app.models import GenerationTask, TaskState, User


router = APIRouter(prefix="/api/v1/selfie", tags=["selfie"])


@router.get("/tasks/{task_id}/image")
def get_selfie_image(
    task_id: str,
    user: User = Depends(get_current_user),
    db: Database = Depends(get_database),
):
    with db.session() as session:
        task = session.get(GenerationTask, task_id)
        if task is None or task.user_id != user.id or task.kind != "selfie":
            raise HTTPException(status_code=404, detail="Selfie task not found")
        if task.state is not TaskState.COMPLETED or not isinstance(task.result, dict):
            raise HTTPException(status_code=409, detail="Selfie result is not ready")
        image_path = task.result.get("image_path")
        mime_type = task.result.get("mime_type") or "image/png"

    if not isinstance(image_path, str):
        raise HTTPException(status_code=404, detail="Selfie image is unavailable")
    root = (Path(os.getenv("DATA_DIR", "/tmp/neyronix-data")) / "generated").resolve()
    target = Path(image_path).resolve()
    if root not in target.parents or not ensure_local(target,user.id):
        raise HTTPException(status_code=404, detail="Selfie image is unavailable")
    return FileResponse(target, media_type=mime_type, filename="neyronix-selfie.png")
