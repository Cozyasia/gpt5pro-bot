from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse

from app.api.dependencies import get_current_user, get_database
from app.db import Database
from app.models import TaskState, User
from app.services.tasks import TaskService


router = APIRouter(prefix="/api/v1", tags=["marketplace"])


@router.get("/marketplace/tasks/{task_id}/images/{image_index}")
def download_marketplace_image(
    task_id: str,
    image_index: int,
    http_request: Request,
    user: User = Depends(get_current_user),
    db: Database = Depends(get_database),
):
    try:
        task = TaskService(db).get_task(task_id, user.id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Marketplace task not found") from exc
    if task.kind != "marketplace" or task.state is not TaskState.COMPLETED:
        raise HTTPException(status_code=409, detail="Marketplace image is not ready")

    result = task.result if isinstance(task.result, dict) else {}
    images = result.get("images") if isinstance(result.get("images"), list) else []
    if image_index < 0 or image_index >= len(images):
        raise HTTPException(status_code=404, detail="Marketplace image not found")
    image = images[image_index]
    raw_path = str(image.get("path") or "") if isinstance(image, dict) else ""
    if not raw_path:
        raise HTTPException(status_code=404, detail="Marketplace image is unavailable")

    image_path = Path(raw_path).resolve()
    data_root = Path(
        getattr(http_request.app.state.config, "data_dir", "/tmp/neyronix-data")
    ).resolve()
    try:
        image_path.relative_to(data_root)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="Marketplace image is unavailable") from exc
    if not image_path.is_file():
        raise HTTPException(status_code=404, detail="Marketplace image is unavailable")

    filename = Path(str(image.get("name") or f"marketplace-{image_index + 1}.png")).name
    return FileResponse(image_path, media_type="image/png", filename=filename)



@router.get("/marketplace/tasks/{task_id}/video")
def download_marketplace_video(
    task_id: str,
    http_request: Request,
    user: User = Depends(get_current_user),
    db: Database = Depends(get_database),
):
    try:
        task = TaskService(db).get_task(task_id, user.id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Marketplace task not found") from exc
    if task.kind != "marketplace" or task.state is not TaskState.COMPLETED:
        raise HTTPException(status_code=409, detail="Marketplace video is not ready")

    result = task.result if isinstance(task.result, dict) else {}
    if result.get("media_type") != "video":
        raise HTTPException(status_code=404, detail="Marketplace video not found")
    raw_path = str(result.get("video_path") or "")
    if not raw_path:
        raise HTTPException(status_code=404, detail="Marketplace video is unavailable")

    video_path = Path(raw_path).resolve()
    data_root = Path(
        getattr(http_request.app.state.config, "data_dir", "/tmp/neyronix-data")
    ).resolve()
    try:
        video_path.relative_to(data_root)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="Marketplace video is unavailable") from exc
    if not video_path.is_file():
        raise HTTPException(status_code=404, detail="Marketplace video is unavailable")

    return FileResponse(video_path, media_type="video/mp4", filename="marketplace-product-review.mp4")
