from pathlib import Path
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
def export_status():
    # A real in-memory smoke test, including Cyrillic, no provider or credits.
    try:
        slides = parse_deck({"slides": [{"title": "Проверка экспорта", "bullets": ["Русский текст"], "photo": None}]})
        pdf = render_deck(slides, [], "pdf")
        pptx = render_deck(slides, [], "pptx")
        return {"pdf": pdf.startswith(b"%PDF-"), "pptx": pptx.startswith(b"PK")}
    except Exception:
        return {"pdf": False, "pptx": False}


@router.get("/tasks/{task_id}/export/{fmt}")
def export_task(task_id: str, fmt: Literal["pdf", "pptx"], request: Request,
                user: User = Depends(get_current_user), db: Database = Depends(get_database)):
    try:
        task = TaskService(db).get_task(task_id, user.id)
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
                if asset is None or asset.user_id != user.id or not asset.uploaded_at or not asset.storage_path:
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
    return Response(data, media_type=media, headers={"Content-Disposition": f'attachment; filename="neyronix-{payload["work_workflow"]}.{fmt}"', "Cache-Control": "private, no-store"})
