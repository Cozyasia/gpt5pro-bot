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


router = APIRouter(prefix="/api/v1", tags=["music"])
_DOWNLOAD_TOKEN_TTL_S = 600
_DOWNLOAD_TOKEN_PURPOSE = "music-track-download"


def _music_track(task_id: str, track_index: int, user_id: int, http_request: Request, db: Database) -> tuple[Path, str, str]:
    try:
        task = TaskService(db).get_task(task_id, user_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Музыкальная задача не найдена") from exc
    if task.kind != "audio" or task.state is not TaskState.COMPLETED:
        raise HTTPException(status_code=409, detail="Музыкальный результат ещё не готов")
    result = task.result if isinstance(task.result, dict) else {}
    tracks = result.get("tracks") if isinstance(result.get("tracks"), list) else []
    if track_index < 0 or track_index >= len(tracks):
        raise HTTPException(status_code=404, detail="Трек не найден")
    item = tracks[track_index]
    raw_path = str(item.get("path") or "") if isinstance(item, dict) else ""
    if not raw_path:
        raise HTTPException(status_code=404, detail="Аудиофайл недоступен")
    audio_path = Path(raw_path).resolve()
    data_root = Path(getattr(http_request.app.state.config, "data_dir", "/tmp/neyronix-data")).resolve()
    try:
        audio_path.relative_to(data_root)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="Аудиофайл недоступен") from exc
    if not ensure_local(audio_path,user_id):
        raise HTTPException(status_code=404, detail="Аудиофайл недоступен")
    name = Path(str(item.get("name") or f"neyronix-track-{track_index + 1}.mp3")).name
    mime_type = str(item.get("mime_type") or "audio/mpeg")
    if mime_type not in {"audio/mpeg", "audio/wav", "audio/ogg", "audio/mp4"}:
        mime_type = "audio/mpeg"
    return audio_path, name, mime_type


def _issue_download_token(task_id: str, track_index: int, user_id: int, secret: str) -> str:
    encoded = base64.urlsafe_b64encode(json.dumps({
        "purpose": _DOWNLOAD_TOKEN_PURPOSE,
        "task_id": task_id,
        "track_index": track_index,
        "sub": user_id,
        "exp": int(time.time()) + _DOWNLOAD_TOKEN_TTL_S,
    }, separators=(",", ":"), sort_keys=True).encode()).decode().rstrip("=")
    signature = hmac.new(secret.encode(), f"{_DOWNLOAD_TOKEN_PURPOSE}.{encoded}".encode(), hashlib.sha256).hexdigest()
    return f"{encoded}.{signature}"


def _token_claims(token: str, task_id: str, track_index: int, secret: str) -> int:
    try:
        encoded, signature = token.split(".", 1)
        expected = hmac.new(secret.encode(), f"{_DOWNLOAD_TOKEN_PURPOSE}.{encoded}".encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected):
            raise ValueError("bad signature")
        padded = encoded + "=" * (-len(encoded) % 4)
        claims = json.loads(base64.urlsafe_b64decode(padded.encode()))
        if (
            not isinstance(claims, dict)
            or claims.get("purpose") != _DOWNLOAD_TOKEN_PURPOSE
            or claims.get("task_id") != task_id
            or int(claims.get("track_index", -1)) != track_index
            or int(claims.get("exp", 0)) <= int(time.time())
        ):
            raise ValueError("invalid claims")
        return int(claims["sub"])
    except (ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=403, detail="Ссылка на скачивание недействительна или устарела") from exc


@router.get("/music/tasks/{task_id}/tracks/{track_index}")
def stream_music_track(
    task_id: str,
    track_index: int,
    http_request: Request,
    user: User = Depends(get_current_user),
    db: Database = Depends(get_database),
):
    path, _name, mime_type = _music_track(task_id, track_index, user.id, http_request, db)
    return FileResponse(path, media_type=mime_type, headers={"Cache-Control": "private, no-store"})


@router.post("/music/tasks/{task_id}/tracks/{track_index}/download-link")
def create_music_download_link(
    task_id: str,
    track_index: int,
    http_request: Request,
    user: User = Depends(get_current_user),
    db: Database = Depends(get_database),
):
    _path, filename, _mime_type = _music_track(task_id, track_index, user.id, http_request, db)
    token = _issue_download_token(task_id, track_index, user.id, http_request.app.state.token_secret)
    file_url = http_request.url_for("download_music_track_file", task_id=task_id, track_index=track_index)
    if file_url.scheme != "https" and file_url.hostname not in {"localhost", "127.0.0.1"}:
        file_url = file_url.replace(scheme="https")
    return {"url": f"{file_url}?{urlencode({'token': token})}", "file_name": filename, "expires_in": _DOWNLOAD_TOKEN_TTL_S}


@router.get("/music/tasks/{task_id}/tracks/{track_index}/file", name="download_music_track_file")
def download_music_track_file(
    task_id: str,
    track_index: int,
    token: str,
    http_request: Request,
    db: Database = Depends(get_database),
):
    user_id = _token_claims(token, task_id, track_index, http_request.app.state.token_secret)
    path, filename, mime_type = _music_track(task_id, track_index, user_id, http_request, db)
    return FileResponse(
        path,
        media_type=mime_type,
        filename=filename,
        headers={
            "Access-Control-Allow-Origin": "https://web.telegram.org",
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )
