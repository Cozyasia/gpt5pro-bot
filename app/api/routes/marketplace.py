import base64
import hashlib
import hmac
import json
import time
from pathlib import Path
from app.services.durable_media import ensure_local
from urllib.parse import urlencode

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
    if not ensure_local(image_path,user_id):
        raise HTTPException(status_code=404, detail="Marketplace image is unavailable")

    filename = Path(str(image.get("name") or f"marketplace-{image_index + 1}.png")).name
    return FileResponse(image_path, media_type="image/png", filename=filename)



_VIDEO_DOWNLOAD_TOKEN_TTL_S = 600
_VIDEO_DOWNLOAD_TOKEN_PURPOSE = "marketplace-video-download"


def _marketplace_video_path(task_id: str, user_id: int, http_request: Request, db: Database) -> Path:
    try:
        task = TaskService(db).get_task(task_id, user_id)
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
    if not ensure_local(video_path,user_id):
        raise HTTPException(status_code=404, detail="Marketplace video is unavailable")
    return video_path


def _issue_video_download_token(task_id: str, user_id: int, secret: str) -> str:
    payload = base64.urlsafe_b64encode(
        json.dumps(
            {
                "purpose": _VIDEO_DOWNLOAD_TOKEN_PURPOSE,
                "task_id": task_id,
                "sub": user_id,
                "exp": int(time.time()) + _VIDEO_DOWNLOAD_TOKEN_TTL_S,
            },
            separators=(",", ":"),
            sort_keys=True,
        ).encode()
    ).decode().rstrip("=")
    signature = hmac.new(
        secret.encode(),
        f"{_VIDEO_DOWNLOAD_TOKEN_PURPOSE}.{payload}".encode(),
        hashlib.sha256,
    ).hexdigest()
    return f"{payload}.{signature}"


def _video_download_user(token: str, task_id: str, secret: str) -> int:
    try:
        payload, signature = token.split(".", 1)
        expected = hmac.new(
            secret.encode(),
            f"{_VIDEO_DOWNLOAD_TOKEN_PURPOSE}.{payload}".encode(),
            hashlib.sha256,
        ).hexdigest()
        if not hmac.compare_digest(signature, expected):
            raise ValueError("invalid signature")
        padded = payload + "=" * (-len(payload) % 4)
        claims = json.loads(base64.urlsafe_b64decode(padded.encode()))
        if not isinstance(claims, dict):
            raise ValueError("invalid claims")
        if (
            claims.get("purpose") != _VIDEO_DOWNLOAD_TOKEN_PURPOSE
            or claims.get("task_id") != task_id
            or int(claims.get("exp", 0)) <= int(time.time())
        ):
            raise ValueError("invalid or expired token")
        return int(claims["sub"])
    except (ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=403, detail="Marketplace download link is invalid or expired") from exc


@router.get("/marketplace/tasks/{task_id}/video")
def download_marketplace_video(
    task_id: str,
    http_request: Request,
    user: User = Depends(get_current_user),
    db: Database = Depends(get_database),
):
    video_path = _marketplace_video_path(task_id, user.id, http_request, db)
    return FileResponse(video_path, media_type="video/mp4", filename="marketplace-product-review.mp4")


@router.post("/marketplace/tasks/{task_id}/video/download-link")
def create_marketplace_video_download_link(
    task_id: str,
    http_request: Request,
    user: User = Depends(get_current_user),
    db: Database = Depends(get_database),
):
    _marketplace_video_path(task_id, user.id, http_request, db)
    token = _issue_video_download_token(task_id, user.id, http_request.app.state.token_secret)
    file_url = http_request.url_for("download_marketplace_video_file", task_id=task_id)
    if file_url.scheme != "https" and file_url.hostname not in {"localhost", "127.0.0.1"}:
        file_url = file_url.replace(scheme="https")
    return {
        "url": f"{file_url}?{urlencode({'token': token})}",
        "file_name": "marketplace-product-review.mp4",
        "expires_in": _VIDEO_DOWNLOAD_TOKEN_TTL_S,
    }


@router.get("/marketplace/tasks/{task_id}/video/file", name="download_marketplace_video_file")
def download_marketplace_video_file(
    task_id: str,
    token: str,
    http_request: Request,
    db: Database = Depends(get_database),
):
    user_id = _video_download_user(token, task_id, http_request.app.state.token_secret)
    video_path = _marketplace_video_path(task_id, user_id, http_request, db)
    return FileResponse(
        video_path,
        media_type="video/mp4",
        filename="marketplace-product-review.mp4",
        headers={
            "Access-Control-Allow-Origin": "https://web.telegram.org",
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )
