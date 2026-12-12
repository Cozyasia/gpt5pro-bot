import base64
import hashlib
import hmac
import json
import time
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlencode
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response

from app.api.dependencies import get_current_user, get_database
from app.db import Database
from app.models import Asset, TaskState, User
from app.services.tasks import TaskService
from app.services.work_deck import parse_deck, render_deck

router = APIRouter(prefix="/api/v1/work", tags=["work"])


@router.get("/export-status")
@lru_cache(maxsize=1)
def export_status():
    # A real in-memory smoke test, including Cyrillic, no provider or credits.
    try:
        import io
        from tempfile import TemporaryDirectory
        from PIL import Image
        from PyPDF2 import PdfReader
        from pptx import Presentation
        slides = parse_deck({"slides": [
            {"title": "Проверка экспорта", "bullets": ["Русский текст"], "photo": 1, "notes": "Заметки"},
            {"title": "Вторая страница", "bullets": ["Проверка структуры"], "photo": None},
        ]})
        with TemporaryDirectory() as tmp:
            image = Path(tmp) / "sample.png"
            Image.new("RGB", (240, 160), "#1679a6").save(image)
            pdf = render_deck(slides, [image], "pdf")
            pptx = render_deck(slides, [image], "pptx")
        pages = PdfReader(io.BytesIO(pdf)).pages
        presentation = Presentation(io.BytesIO(pptx))
        return {"pdf": len(pages) == 2 and "Русский текст" in pages[0].extract_text(),
                "pptx": len(presentation.slides) == 2 and any(
                    shape.shape_type == 13 for shape in presentation.slides[0].shapes
                ) and "Заметки" in presentation.slides[0].notes_slide.notes_text_frame.text}
    except Exception:
        return {"pdf": False, "pptx": False}


def _export_task(task_id: str, fmt: str, request: Request, user_id: int, db: Database):
    try:
        task = TaskService(db).get_task(task_id, user_id)
    except KeyError as exc:
        raise HTTPException(404, "Задача не найдена") from exc
    payload = task.payload if isinstance(task.payload, dict) else {}
    if task.kind != "text" or task.state is not TaskState.COMPLETED or payload.get("work_workflow") not in {"presentation", "catalog"}:
        raise HTTPException(409, "Готовый результат презентации или каталога не найден")
    try:
        slides = parse_deck(task.result)
        asset_ids = payload.get("asset_ids") or []
        if not isinstance(asset_ids, list) or len(asset_ids) > 24:
            raise ValueError("Некорректный список фотографий")
        photos = []
        root = Path(request.app.state.storage_dir).resolve()
        with db.session() as session:
            for asset_id in asset_ids:
                asset = session.get(Asset, asset_id)
                if asset is None or asset.user_id != user_id or not asset.uploaded_at or not asset.storage_path:
                    raise HTTPException(404, "Исходная фотография недоступна")
                if asset.mime_type not in {"image/jpeg", "image/png", "image/webp"}:
                    raise ValueError("Недопустимый формат фотографии")
                path = Path(asset.storage_path).resolve()
                if not path.is_relative_to(root) or not path.is_file():
                    raise HTTPException(404, "Исходная фотография недоступна")
                photos.append(path)
        data = render_deck(slides, photos, fmt)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except (OSError, RuntimeError) as exc:
        raise HTTPException(503, "Не удалось подготовить файл. Повторите экспорт позже.") from exc
    media = "application/pdf" if fmt == "pdf" else "application/vnd.openxmlformats-officedocument.presentationml.presentation"
    return Response(data, media_type=media, headers={"Content-Disposition": f'attachment; filename="neyronix-{payload["work_workflow"]}.{fmt}"', "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff", "Access-Control-Allow-Origin": "https://web.telegram.org"})


def _download_signature(encoded, secret):
    return hmac.new(secret.encode(), ("work-export." + encoded).encode(), hashlib.sha256).hexdigest()


@router.get("/tasks/{task_id}/export/{fmt}")
def export_task(task_id: str, fmt: Literal["pdf", "pptx"], request: Request,
                user: User = Depends(get_current_user), db: Database = Depends(get_database)):
    return _export_task(task_id, fmt, request, user.id, db)


@router.post("/tasks/{task_id}/export/{fmt}/download-link")
def create_download_link(task_id: str, fmt: Literal["pdf", "pptx"], request: Request,
                         user: User = Depends(get_current_user), db: Database = Depends(get_database)):
    # Verify the completed artifact and all its assets before sending the native download.
    _export_task(task_id, fmt, request, user.id, db)
    encoded = base64.urlsafe_b64encode(json.dumps({
        "task": task_id, "fmt": fmt, "sub": user.id, "exp": int(time.time()) + 300
    }, separators=(",", ":")).encode()).decode().rstrip("=")
    token = encoded + "." + _download_signature(encoded, request.app.state.token_secret)
    url = request.url_for("work_export_file", task_id=task_id, fmt=fmt)
    if url.scheme != "https" and url.hostname not in {"localhost", "127.0.0.1"}:
        url = url.replace(scheme="https")
    return {"url": f"{url}?{urlencode({'token': token})}", "file_name": f"neyronix-{task_id}.{fmt}", "expires_in": 300}


@router.get("/tasks/{task_id}/export/{fmt}/file", name="work_export_file")
def download_file(task_id: str, fmt: Literal["pdf", "pptx"], token: str, request: Request,
                  db: Database = Depends(get_database)):
    try:
        if len(token) > 2048:
            raise ValueError("invalid token")
        encoded, signature = token.split(".", 1)
        if not hmac.compare_digest(signature, _download_signature(encoded, request.app.state.token_secret)):
            raise ValueError("invalid signature")
        claims = json.loads(base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)))
        if claims["task"] != task_id or claims["fmt"] != fmt or int(claims["exp"]) <= int(time.time()):
            raise ValueError("expired or mismatched token")
        user_id = int(claims["sub"])
    except (ValueError, KeyError, TypeError) as exc:
        raise HTTPException(403, "Ссылка на скачивание недействительна или устарела") from exc
    return _export_task(task_id, fmt, request, user_id, db)
