import hmac
import math
import os
from datetime import timedelta
import re
import shutil
import subprocess
import time
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from app.api.dependencies import get_current_user, get_database
from app.db import Database
from app.models import Asset, GenerationTask, Project, TaskState, User, utcnow
from app.providers.base import ProviderRequest
from app.providers.text import system_prompt_for_mode
from app.services.tasks import TaskService, provider_task_recovery_stale_seconds
from app.services.work_inputs import resolve_work_input
from app.services.live_research import needs_search, user_query, verify_search_quote
from app.providers.video_continue import source_meta
from app.providers.video_translation import validate_source
from app.providers.avatar import resolve_avatar_input, check_eligible
from app.providers.character import resolve_character, KINDS
from app.providers.music_clip import resolve_clip
from app.services.durable_media import ensure_local
from app.services.credits import CreditService, InsufficientCredits
from app.services.shared_wallet import reserve_owner_pilot, queue_owner_task, get_intent, WalletUnavailable, paid_enabled
from app.services.tasks import as_utc
from app.services.estimates import issue_estimate_token, verify_estimate_token
from app.services.telegram_entitlements import EntitlementUnavailable, has_unlimited, has_owner_unlimited
from app.services.model_catalog import default_model_for_kind, get_model_definition
from app.providers.singing_video import provider_input_signature
from app.workers.tasks import run_generation_task


router = APIRouter(prefix="/api/v1", tags=["generations"])


class GenerationRequest(BaseModel):
    kind: str
    payload: dict


class GenerationConfirm(GenerationRequest):
    idempotency_key: str = Field(min_length=1, max_length=160)
    estimated_credits: int = Field(ge=0)
    estimate_token: str = Field(min_length=1)


def confirmed_price(db, user, request, provider_estimate, *, provider=None, kind=None, payload=None, media_size=None):
    try:
        unlimited = has_unlimited(db, user.id, request.app.state.config.bot_token)
        if provider_estimate.provider_name in {'neyronix-kling-owner-pilot','neyronix-character-owner-pilot','neyronix-music-clip-owner-pilot'}:
            if not unlimited or not has_owner_unlimited(db,user.id,request.app.state.config.bot_token):
                raise HTTPException(403,'Закрытый тест доступен только владельцу')
        if provider_estimate.provider_name == 'heygen-avatar-iv-relay':
            if not unlimited:
                raise HTTPException(403, 'Закрытый тест аватаров доступен только владельцу')
            check_eligible(db,user.id,request.app.state.config.bot_token)
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    except EntitlementUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc
    if not unlimited and provider_estimate.credits <= 0:
        raise HTTPException(503, "Тариф не настроен")
    from app.services.unified_tariffs import effective_price, TariffUnavailable
    try:
        if paid_enabled() and not unlimited:
            from app.services.unified_tariffs import mode, strict_scope
            if mode() != 'strict' or not strict_scope(kind,payload or {}):
                raise TariffUnavailable('Paid shared tariff not verified')
        price = effective_price(provider, kind, payload or {}, provider_estimate.credits,
                                unlimited=unlimited, media_size=media_size)
    except TariffUnavailable as exc:
        raise HTTPException(503, "Тариф этой операции пока не подтверждён") from exc
    return price, unlimited


def get_provider(http_request: Request, kind: str, payload: dict | None = None):
    payload = payload or {}
    model_id = str(payload.get("model_id") or "").strip()
    model = get_model_definition(model_id) if model_id else default_model_for_kind(kind)
    if model is None and model_id:
        model = http_request.app.state.comet_catalog.get_public_model(model_id)
    if model_id and model is None:
        raise HTTPException(status_code=400, detail=f"Unknown model: {model_id}")
    if model is not None:
        model_kind = model.kind if hasattr(model, "kind") else str(model.get("kind") or "")
        if model_kind != kind:
            raise HTTPException(status_code=409, detail="Selected model does not match generation kind")
        model_web_enabled = model.web_enabled if hasattr(model, "web_enabled") else bool(model.get("web_enabled"))
        if not model_web_enabled:
            raise HTTPException(status_code=409, detail="This model is currently available through Telegram; Web integration is in progress")
        if isinstance(model, dict) and model.get("source") == "comet":
            provider_kind = f"comet_{kind}"
        else:
            provider_kind = model.provider_kind
    else:
        provider_kind = kind
    provider = http_request.app.state.providers.get(provider_kind)
    if provider is None:
        raise HTTPException(status_code=400, detail=f"Unsupported generation kind: {kind}")
    return provider


def provider_is_available(provider) -> bool:
    return getattr(provider, "available", getattr(provider, "client", None) and getattr(provider.client, "available", True)) is not False


def validate_video_request(payload: dict) -> None:
    if set(payload) - {"model_id", "prompt", "asset_ids", "reference_asset_id", "seconds", "size"}:
        raise HTTPException(422, "Недопустимые параметры видео")
    if not isinstance(payload.get("prompt"), str) or not 1 <= len(payload["prompt"].strip()) <= 4000:
        raise HTTPException(422, "Опишите видео (до 4000 символов)")
    ids = payload.get("asset_ids", [])
    if not isinstance(ids, list) or len(ids) > 1 or any(not isinstance(i, str) or len(i) > 64 for i in ids):
        raise HTTPException(422, "Загрузите одно исходное изображение")
    if payload.get("reference_asset_id") and payload["reference_asset_id"] not in ids:
        raise HTTPException(422, "Исходное изображение не загружено")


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
            if not ensure_local(asset.storage_path,user.id):
                raise HTTPException(503,"Исходный файл недоступен")


def prepare_selfie_payload(db: Database,user:User,payload:dict,task_id:str)->dict:
    from app.providers.selfie import verified_image,_PRESET_PROMPTS
    from app.services.durable_media import root
    if set(payload)-{"model_id","project_id","asset_ids","reference_asset_id","prompt","preset"}:
        raise HTTPException(422,"Недопустимые параметры селфи")
    ids=payload.get("asset_ids",[])
    if not isinstance(ids,list) or len(ids)!=1 or not isinstance(ids[0],str) or not 1<=len(ids[0])<=64 or payload.get("reference_asset_id",ids[0])!=ids[0]:
        raise HTTPException(422,"Загрузите одно исходное фото")
    if not isinstance(payload.get("prompt"),str) or not 1<=len(payload["prompt"].strip())<=2000 or payload.get("preset","celebrity") not in tuple(_PRESET_PROMPTS):
        raise HTTPException(422,"Укажите корректный сценарий селфи")
    with db.session() as session:
        asset=session.get(Asset,ids[0])
        if asset is None or asset.user_id!=user.id or not asset.uploaded_at or not asset.storage_path:
            raise HTTPException(409,"Исходное фото недоступно")
        if payload.get("project_id") and payload["project_id"]!=asset.project_id:
            raise HTTPException(422,"Фото не принадлежит проекту")
        path=Path(asset.storage_path).resolve()
        if not path.is_relative_to(root()/"assets"/str(user.id)) or not 0<asset.size_bytes<=12*1024*1024 or not ensure_local(path,user.id):
            raise HTTPException(422,"Исходное фото недоступно или слишком велико")
        try:
            if path.stat().st_size!=asset.size_bytes:
                raise ValueError("size")
            _,mime=verified_image(path.read_bytes())
            if mime!=asset.mime_type:
                raise ValueError("mime")
        except (ValueError,OSError) as exc:
            raise HTTPException(422,"Некорректное исходное фото") from exc
        return {**payload,"reference_asset_id":asset.id,"reference_path":str(path),"mime_type":mime,
                "output_path":str(root()/"generated"/str(user.id)/(task_id+".png"))}


def validate_image_request(payload: dict) -> None:
    if set(payload)-{"model_id","prompt","asset_ids","reference_asset_id"}:
        raise HTTPException(422,"Недопустимые параметры изображения")
    ids = payload.get("asset_ids", [])
    if not isinstance(ids,list) or len(ids)>1 or any(not isinstance(i,str) or not 1<=len(i)<=64 for i in ids):
        raise HTTPException(422,"Загрузите одно исходное изображение")
    if payload.get("reference_asset_id") and payload["reference_asset_id"] not in ids:
        raise HTTPException(422,"Исходное изображение не загружено")
    if not isinstance(payload.get("prompt"),str) or not 1<=len(payload["prompt"].strip())<=4000:
        raise HTTPException(422,"Опишите изображение (до 4000 символов)")


def prepare_image_payload(db: Database, user: User, payload: dict) -> dict:
    """Resolve one owned reference image for a Web image-edit task."""
    asset_ids = payload.get("asset_ids") or []
    asset_id = str(payload.get("reference_asset_id") or (asset_ids[0] if asset_ids else "")).strip()
    if not asset_id:
        return dict(payload)
    with db.session() as session:
        asset = session.get(Asset, asset_id)
        if asset is None or asset.user_id != user.id or not asset.uploaded_at or not asset.storage_path:
            raise HTTPException(status_code=409, detail="Uploaded reference image is required")
        if asset.mime_type not in {"image/png", "image/jpeg", "image/webp"} or not 0<asset.size_bytes<=12*1024*1024:
            raise HTTPException(status_code=400, detail="Reference must be a PNG, JPEG or WebP image up to 12 MiB")
        from app.services.durable_media import root
        from app.providers.selfie import verified_image
        path=Path(asset.storage_path).resolve()
        if not path.is_relative_to(root()/"assets"/str(user.id)) or not ensure_local(path,user.id):
            raise HTTPException(422,"Исходное изображение недоступно")
        try:
            if path.stat().st_size!=asset.size_bytes:
                raise ValueError("Reference size mismatch")
            _,actual_mime=verified_image(path.read_bytes())
            if actual_mime!=asset.mime_type:
                raise ValueError("Reference MIME mismatch")
        except (ValueError,OSError) as exc:
            raise HTTPException(422,"Некорректное исходное изображение") from exc
        resolved = dict(payload)
        resolved["reference_asset_id"] = asset.id
        resolved["reference_path"] = asset.storage_path
        resolved["mime_type"] = asset.mime_type
        return resolved


def validate_marketplace_request(payload: dict) -> None:
    if set(payload) - {"model_id","project_id","marketplace","output","brief","shot_roles","asset_ids","video_script","video_duration_seconds","aspect_ratio"}:
        raise HTTPException(422,"Недопустимые параметры Marketplace")
    marketplace = str(payload.get("marketplace") or "")
    if marketplace not in {"wildberries", "ozon", "yandex", "amazon", "generic", "avito"}:
        raise HTTPException(status_code=422, detail="Выберите поддерживаемый маркетплейс")
    output = str(payload.get("output") or "")
    if output not in {"photos", "infographics", "video", "complete"}:
        raise HTTPException(status_code=422, detail="Выберите формат результата Marketplace")
    brief = payload.get("brief")
    if not isinstance(brief, str) or not brief.strip() or len(brief) > 4000:
        raise HTTPException(status_code=422, detail="Добавьте описание товара и подтверждённые характеристики")
    roles = payload.get("shot_roles", [])
    if not isinstance(roles, list) or any(not isinstance(item, str) for item in roles):
        raise HTTPException(status_code=422, detail="Проверьте выбранные дополнительные кадры")
    required_roles = {"photos": 2, "complete": 3}.get(output, 0)
    allowed_roles = {"angle", "detail", "lifestyle", "packaging", "contents"}
    if len(roles) != required_roles or len(set(roles)) != len(roles) or any(item not in allowed_roles for item in roles):
        raise HTTPException(status_code=422, detail="Проверьте число дополнительных кадров для выбранного комплекта")
    if output == "video":
        script = payload.get("video_script")
        duration = payload.get("video_duration_seconds")
        if not isinstance(script, str) or not script.strip() or len(script) > 1200 or len(script.split()) > 40:
            raise HTTPException(status_code=422, detail="Для видео нужен проверенный текст озвучки до 40 слов")
        if duration != 15 or payload.get("aspect_ratio") != "9:16":
            raise HTTPException(status_code=422, detail="Видеобзор Marketplace создаётся в формате 9:16 длительностью 15 секунд")
    asset_ids = payload.get("asset_ids")
    if not isinstance(asset_ids, list) or not 1 <= len(asset_ids) <= 30 or any(not isinstance(i,str) or not 1<=len(i)<=64 for i in asset_ids):
        raise HTTPException(status_code=422, detail="Загрузите от 1 до 30 фотографий товара")
    if len({str(item) for item in asset_ids}) != len(asset_ids):
        raise HTTPException(status_code=422, detail="В списке фотографий есть дубликаты")


def validate_music_request(payload: dict) -> None:
    if set(payload)-{"model_id","prompt","lyrics","preset","instrumental"}:
        raise HTTPException(422,"Недопустимые параметры музыки")
    if type(payload.get("instrumental",False)) is not bool:
        raise HTTPException(422,"Некорректный режим инструментала")
    if (payload.get("instrumental") is True or payload.get("preset")=="instrumental") and payload.get("lyrics"):
        raise HTTPException(422,"Для инструментала уберите текст песни")
    prompt = payload.get("prompt")
    lyrics = payload.get("lyrics", "")
    preset = payload.get("preset", "custom")
    if not isinstance(prompt, str) or not isinstance(lyrics, str):
        raise HTTPException(status_code=422, detail="Проверьте описание и текст песни")
    if not prompt.strip() and not lyrics.strip():
        raise HTTPException(status_code=422, detail="Опишите идею или добавьте текст песни")
    if len(prompt) > 4000 or len(lyrics) > 4000:
        raise HTTPException(status_code=422, detail="Описание и текст песни должны быть короче 4000 символов")
    if not isinstance(preset, str) or preset not in {"jingle", "reels_intro", "background", "vocal_song", "instrumental", "tropical_luxury", "custom"}:
        raise HTTPException(status_code=422, detail="Выберите музыкальный сценарий из списка")



def validate_text_request(payload: dict) -> None:
    prompt = payload.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 50_000:
        raise HTTPException(status_code=422, detail="Введите запрос длиной не более 50 000 символов")
    try:
        system_prompt_for_mode(payload.get("assistant_mode"))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Выбран неизвестный режим AI-помощника") from exc


def prepare_music_payload(user: User, payload: dict, task_id: str) -> dict:
    resolved = dict(payload)
    # These are generated by the server, never trusted from the browser.
    resolved["task_id"] = task_id
    resolved["user_id"] = str(user.id)
    return resolved


def validate_marketplace_assets(db: Database, user: User, payload: dict) -> None:
    project_id = payload.get("project_id")
    with db.session() as session:
        if project_id is not None:
            if not isinstance(project_id,str) or not 1<=len(project_id)<=64:
                raise HTTPException(422,"Некорректный проект")
            project = session.get(Project,project_id)
            if project is None or project.user_id != user.id:
                raise HTTPException(404,"Проект не найден")
        for asset_id in payload["asset_ids"]:
            asset=session.get(Asset,asset_id)
            if asset is None or asset.user_id!=user.id or (project_id is not None and asset.project_id!=project_id):
                raise HTTPException(404,"Фото товара не найдено")
            if not asset.uploaded_at or not asset.storage_path:
                raise HTTPException(409,"Фото ещё не загружено")
            if asset.mime_type not in {"image/png","image/jpeg","image/webp"} or not 0<asset.size_bytes<=20_000_000:
                raise HTTPException(422,"Загрузите JPEG, PNG или WebP до 20 МБ")
            if not ensure_local(asset.storage_path,user.id):
                raise HTTPException(503,"Исходное фото недоступно")


def prepare_marketplace_payload(db: Database, user: User, payload: dict, task_id: str) -> dict:
    asset_ids = payload.get("asset_ids") or []
    paths: list[str] = []
    mime_types: list[str] = []
    with db.session() as session:
        for asset_id in asset_ids:
            asset = session.get(Asset, str(asset_id))
            if asset is None or asset.user_id != user.id or not asset.uploaded_at or not asset.storage_path:
                raise HTTPException(status_code=409, detail="Загруженное фото товара не найдено")
            if asset.mime_type not in {"image/png", "image/jpeg", "image/webp"}:
                raise HTTPException(status_code=400, detail="Поддерживаются только JPEG, PNG и WebP")
            if asset.size_bytes <= 0 or asset.size_bytes > 20_000_000:
                raise HTTPException(status_code=400, detail="Размер каждой фотографии должен быть не более 20 МБ")
            paths.append(asset.storage_path)
            mime_types.append(asset.mime_type)
    resolved = dict(payload)
    resolved["reference_paths"] = paths
    resolved["reference_mime_types"] = mime_types
    resolved["task_id"] = task_id
    resolved["user_id"] = user.id
    return resolved


def prepare_video_payload(db: Database, user: User, payload: dict, task_id: str, data_dir: str) -> dict:
    """Resolve an optional owned image reference and reserve a server output path."""
    asset_ids = payload.get("asset_ids") or []
    asset_id = str(payload.get("reference_asset_id") or (asset_ids[0] if asset_ids else "")).strip()
    resolved = dict(payload)
    if asset_id:
        with db.session() as session:
            asset = session.get(Asset, asset_id)
            if asset is None or asset.user_id != user.id or not asset.uploaded_at or not asset.storage_path:
                raise HTTPException(status_code=409, detail="Uploaded video reference image is required")
            if asset.mime_type not in {"image/png", "image/jpeg", "image/webp"}:
                raise HTTPException(status_code=400, detail="Video reference must be a PNG, JPEG or WebP image")
            resolved["reference_asset_id"] = asset.id
            resolved["reference_path"] = asset.storage_path
            resolved["mime_type"] = asset.mime_type
    if str(payload.get("model_id") or "") == "music-video-vocal-clip":
        audio_id = str(payload.get("audio_asset_id") or "").strip()
        if not audio_id:
            raise HTTPException(status_code=409, detail="Загрузите исходную аудиодорожку")
        with db.session() as session:
            audio = session.get(Asset, audio_id)
            if audio is None or audio.user_id != user.id or not audio.uploaded_at or not audio.storage_path:
                raise HTTPException(status_code=409, detail="Загруженный аудиофайл не найден")
            if audio.mime_type not in {
                "audio/mpeg", "audio/mp3", "audio/wav", "audio/x-wav",
                "audio/mp4", "audio/x-m4a", "audio/aac", "audio/x-aac",
            }:
                raise HTTPException(status_code=400, detail="Загрузите MP3, WAV, M4A или AAC")
            audio_path = Path(audio.storage_path)
            if not audio_path.is_file():
                raise HTTPException(status_code=409, detail="Исходная аудиодорожка недоступна")
            ffprobe = shutil.which("ffprobe")
            if not ffprobe:
                raise HTTPException(status_code=503, detail="На сервере не настроена проверка длительности аудио")
            try:
                result = subprocess.run(
                    [ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "default=nk=1:nw=1", str(audio_path)],
                    capture_output=True, text=True, timeout=20, check=False,
                )
                source_duration = float(result.stdout.strip())
            except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
                raise HTTPException(status_code=400, detail="Не удалось прочитать длительность аудио") from exc
            try:
                clip_duration = int(payload.get("seconds") or 15)
                start_seconds = float(payload.get("start_seconds") or 0)
            except (TypeError, ValueError) as exc:
                raise HTTPException(status_code=422, detail="Укажите начало и длительность фрагмента") from exc
            if clip_duration not in {10, 15, 30, 60}:
                raise HTTPException(status_code=422, detail="Выберите 10, 15, 30 или 60 секунд")
            if not math.isfinite(start_seconds) or start_seconds < 0 or start_seconds + clip_duration > source_duration + 0.05:
                raise HTTPException(status_code=422, detail="Выбранный отрывок выходит за длительность песни")
            resolved.update({
                "audio_asset_id": audio.id,
                "audio_path": str(audio_path),
                "audio_mime_type": audio.mime_type,
                "start_seconds": start_seconds,
                "seconds": clip_duration,
                "provider_model": "seedance-2-5",
                "provider_task_id": task_id,
                "music_video": True,
            })
    resolved["output_path"] = str(Path(data_dir) / "generated" / str(user.id) / f"{task_id}.mp4")
    return resolved


@router.get("/music-video/provider-input/{task_id}/{filename}")
def get_music_video_provider_input(
    task_id: str,
    filename: str,
    expires: int,
    signature: str,
    request: Request,
    db: Database = Depends(get_database),
):
    """Short-lived public audio URL fetched by Kling; access is signed per task/file."""
    if not re.fullmatch(r"[0-9a-f-]{36}", task_id) or not re.fullmatch(r"audio_\d+\.wav", filename):
        raise HTTPException(status_code=404, detail="Provider input not found")
    now = int(time.time())
    if expires < now or expires > now + 1800:
        raise HTTPException(status_code=404, detail="Provider input link expired")
    expected = provider_input_signature(request.app.state.token_secret, task_id, filename, expires)
    if not hmac.compare_digest(expected, signature):
        raise HTTPException(status_code=404, detail="Provider input not found")
    with db.session() as session:
        task = session.get(GenerationTask, task_id)
        if (
            task is None
            or task.kind != "video"
            or task.state is not TaskState.RUNNING
            or not isinstance(task.payload, dict)
            or task.payload.get("model_id") != "music-video-vocal-clip"
        ):
            raise HTTPException(status_code=404, detail="Provider input not found")
    root = (Path(request.app.state.config.data_dir) / "music-video-input" / task_id).resolve()
    target = (root / filename).resolve()
    if root not in target.parents or not target.is_file():
        raise HTTPException(status_code=404, detail="Provider input not found")
    return FileResponse(target, media_type="audio/wav", filename=filename, headers={"Cache-Control": "no-store"})


def public_task_result(task: GenerationTask) -> object:
    if task.state is not TaskState.COMPLETED and isinstance(task.result,dict) and any(k in task.result for k in ("_media_pending","_wallet_failure")):
        return None
    if task.kind=="image" and task.state is TaskState.COMPLETED and isinstance(task.result,dict) and task.result.get("image_path"):
        return {"image_url":f"/api/v1/tasks/{task.id}/image","model":task.result.get("model")}
    if task.kind == "work_speech" and task.state is TaskState.COMPLETED:
        result = task.result if isinstance(task.result, dict) else {}
        return {"text": result.get("text"), "audio_url": f"/api/v1/work/tasks/{task.id}/speech" if result.get("audio_path") else None}
    if task.kind == "character_anchor" and task.state is TaskState.COMPLETED:
        return {"image_url":f"/api/v1/work/tasks/{task.id}/character-anchor"}
    if task.kind == "selfie" and task.state is TaskState.COMPLETED:
        return {"image_url": f"/api/v1/selfie/tasks/{task.id}/image"}
    if task.kind == "audio" and task.state is TaskState.COMPLETED:
        result = task.result if isinstance(task.result, dict) else {}
        raw_tracks = result.get("tracks") if isinstance(result.get("tracks"), list) else []
        return {
            "model": result.get("model"),
            "tracks": [
                {
                    "index": index,
                    "name": Path(str(item.get("name") or f"track-{index + 1}.mp3")).name,
                    "title": str(item.get("title") or f"Трек {index + 1}")[:160],
                    "url": f"/api/v1/music/tasks/{task.id}/tracks/{index}",
                }
                for index, item in enumerate(raw_tracks)
                if isinstance(item, dict) and isinstance(item.get("path"), str)
            ],
        }
    if task.kind == "marketplace" and task.state is TaskState.COMPLETED:
        result = task.result if isinstance(task.result, dict) else {}
        if result.get("media_type") == "video" and result.get("video_path"):
            return {
                "media_type": "video",
                "marketplace": result.get("marketplace"),
                "model": result.get("model"),
                "video_url": f"/api/v1/marketplace/tasks/{task.id}/video",
                "seconds": result.get("seconds"),
                "size": result.get("size"),
            }
        raw_images = result.get("images") if isinstance(result.get("images"), list) else []
        images = [
            {"index": index, "name": item.get("name"), "label": item.get("label")}
            for index, item in enumerate(raw_images)
            if isinstance(item, dict) and isinstance(item.get("path"), str)
        ]
        return {
            "marketplace": result.get("marketplace"),
            "model": result.get("model"),
            "images": images,
        }
    if task.kind in {"video", "video_continue", "video_dub", "video_translate_lipsync", "video_lipsync", "talking_avatar", "character_video", "music_clip"} and task.state is TaskState.COMPLETED:
        result = task.result if isinstance(task.result, dict) else {}
        if result.get("video_path"):
            return {
                "video_url": f"/api/v1/tasks/{task.id}/video",
                "model": result.get("model"),
                "seconds": result.get("seconds"),
                "size": result.get("size"),
                "audio_start_seconds": result.get("audio_start_seconds"),
            }
        if result.get("video_url"):
            return result
    return task.result


@router.post("/generations/estimate")
def estimate_generation(
    payload: GenerationRequest,
    http_request: Request,
    user: User = Depends(get_current_user),
    db: Database = Depends(get_database),
):
    if payload.kind == "selfie":
        prepare_selfie_payload(db,user,payload.payload,"validation-only")
    if payload.kind == "image":
        validate_image_request(payload.payload)
        prepare_image_payload(db,user,payload.payload)
    if payload.kind == "video":
        validate_video_request(payload.payload)
    if payload.kind == "marketplace":
        validate_marketplace_request(payload.payload)
        validate_marketplace_assets(db,user,payload.payload)
    if payload.kind == "audio":
        validate_music_request(payload.payload)
    if payload.kind == "text":
        validate_text_request(payload.payload)
        from app.services.text_context import resolve_context
        try:
            resolve_context(db,user.id,payload.payload)
        except LookupError as exc:
            raise HTTPException(404,str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422,str(exc)) from exc
    if payload.kind == "music_clip":
        try:
            clip_input=resolve_clip(db,user.id,payload.payload)
        except ValueError as exc:
            raise HTTPException(422,str(exc)) from exc
    elif payload.kind in KINDS:
        try:
            character_input=resolve_character(db,user.id,payload.kind,payload.payload)
        except ValueError as exc:
            raise HTTPException(422,str(exc)) from exc
    elif payload.kind == "talking_avatar":
        try:
            resolve_avatar_input(db,user.id,payload.payload)
        except ValueError as exc:
            raise HTTPException(422,str(exc)) from exc
    elif payload.kind in {"work_analysis", "work_speech", "video_continue", "video_dub", "video_translate_lipsync", "video_lipsync"}:
        try:
            source = resolve_work_input(db, user.id, payload.kind, payload.payload)
            if payload.kind == 'video_continue':
                source_metadata = source_meta(source['path'])
            elif payload.kind in {'video_dub','video_translate_lipsync','video_lipsync'}:
                validate_source(source['path'], payload.kind != 'video_dub', require_audio=payload.kind != 'video_lipsync')
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
    else:
        validate_assets(db, user, payload.payload)
    provider = get_provider(http_request, payload.kind, payload.payload)
    if not provider_is_available(provider):
        raise HTTPException(status_code=503, detail=f"Provider for {payload.kind} is not configured")
    try:
        estimate = provider.estimate_cost(ProviderRequest(payload.kind, payload.payload))
    except EntitlementUnavailable as exc:
        raise HTTPException(503,str(exc)) from exc
    media_size = None
    if payload.kind == "video_continue":
        from app.providers.video_continue import canvas_size
        media_size = "x".join(map(str, canvas_size(source_metadata)))
    credits, unlimited = confirmed_price(db, user, http_request, estimate, provider=provider,
                                        kind=payload.kind, payload=payload.payload, media_size=media_size)
    if getattr(payload,"kind",None)=="text" and needs_search(payload.payload):
        if payload.payload.get("work_workflow") in {"presentation","catalog"}:
            raise HTTPException(422,"Сначала получите интернет-сводку, затем используйте её как данные презентации.")
        try:
            verify_search_quote(db,user.id,http_request.app.state.config.bot_token,payload.payload)
        except PermissionError as exc:
            raise HTTPException(403,str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422,str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(503,str(exc)) from exc
    estimate_token, expires_at = issue_estimate_token(
        user_id=user.id,
        kind=payload.kind,
        payload={**payload.payload,'_character_hashes':character_input['input_hashes']} if payload.kind in KINDS else {**payload.payload,'_clip_hashes':clip_input['hashes']} if payload.kind=='music_clip' else payload.payload,
        provider=estimate.provider_name,
        credits=credits,
        secret=http_request.app.state.token_secret,
    )
    return {"provider": estimate.provider_name, "credits": credits, "unlimited": unlimited, "estimate_token": estimate_token, "expires_at": expires_at}


@router.post("/generations/confirm", status_code=status.HTTP_202_ACCEPTED)
def confirm_generation(
    payload: GenerationConfirm,
    http_request: Request,
    background_tasks: BackgroundTasks,
    user: User = Depends(get_current_user),
    db: Database = Depends(get_database),
):
    provider = get_provider(http_request, payload.kind, payload.payload)
    if not provider_is_available(provider):
        raise HTTPException(status_code=503, detail=f"Provider for {payload.kind} is not configured")
    if payload.kind == "selfie":
        prepare_selfie_payload(db,user,payload.payload,"validation-only")
    if payload.kind == "image":
        validate_image_request(payload.payload)
        prepare_image_payload(db,user,payload.payload)
    if payload.kind == "video":
        validate_video_request(payload.payload)
    if payload.kind == "marketplace":
        validate_marketplace_request(payload.payload)
        validate_marketplace_assets(db,user,payload.payload)
    if payload.kind == "audio":
        validate_music_request(payload.payload)
    if payload.kind == "text":
        validate_text_request(payload.payload)
        from app.services.text_context import resolve_context
        try:
            resolve_context(db,user.id,payload.payload)
        except LookupError as exc:
            raise HTTPException(404,str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422,str(exc)) from exc
    if payload.kind == "music_clip":
        try:
            clip_input=resolve_clip(db,user.id,payload.payload)
        except ValueError as exc:
            raise HTTPException(422,str(exc)) from exc
    elif payload.kind in KINDS:
        try:
            character_input=resolve_character(db,user.id,payload.kind,payload.payload)
        except ValueError as exc:
            raise HTTPException(422,str(exc)) from exc
    elif payload.kind == "talking_avatar":
        try:
            resolve_avatar_input(db,user.id,payload.payload)
        except ValueError as exc:
            raise HTTPException(422,str(exc)) from exc
    elif payload.kind in {"work_analysis", "work_speech", "video_continue", "video_dub", "video_translate_lipsync", "video_lipsync"}:
        try:
            source = resolve_work_input(db, user.id, payload.kind, payload.payload)
            if payload.kind == 'video_continue':
                source_metadata = source_meta(source['path'])
            elif payload.kind in {'video_dub','video_translate_lipsync','video_lipsync'}:
                validate_source(source['path'], payload.kind != 'video_dub', require_audio=payload.kind != 'video_lipsync')
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
    else:
        validate_assets(db, user, payload.payload)
    try:
        estimate = provider.estimate_cost(ProviderRequest(payload.kind, payload.payload))
    except EntitlementUnavailable as exc:
        raise HTTPException(503,str(exc)) from exc
    media_size = None
    if payload.kind == "video_continue":
        from app.providers.video_continue import canvas_size
        media_size = "x".join(map(str, canvas_size(source_metadata)))
    credits, unlimited = confirmed_price(db, user, http_request, estimate, provider=provider,
                                        kind=payload.kind, payload=payload.payload, media_size=media_size)
    if getattr(payload,"kind",None)=="text" and needs_search(payload.payload):
        if payload.payload.get("work_workflow") in {"presentation","catalog"}:
            raise HTTPException(422,"Сначала получите интернет-сводку, затем используйте её как данные презентации.")
        try:
            verify_search_quote(db,user.id,http_request.app.state.config.bot_token,payload.payload)
        except PermissionError as exc:
            raise HTTPException(403,str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422,str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(503,str(exc)) from exc
    if credits != payload.estimated_credits:
        raise HTTPException(status_code=409, detail="Credit estimate is stale")
    try:
        verify_estimate_token(
            payload.estimate_token,
            user_id=user.id,
            kind=payload.kind,
            payload={**payload.payload,'_character_hashes':character_input['input_hashes']} if payload.kind in KINDS else {**payload.payload,'_clip_hashes':clip_input['hashes']} if payload.kind=='music_clip' else payload.payload,
            provider=estimate.provider_name,
            credits=credits,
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
    if payload.kind=="music_clip":
        task_payload={**payload.payload,"_clip_hashes":clip_input["hashes"]}
        with db.session() as session:
            stored=session.get(GenerationTask,task.id)
            if stored is not None:
                stored.payload=task_payload
        task.payload=task_payload
    elif payload.kind in KINDS:
        task_payload={**payload.payload,"_character_hashes":character_input["input_hashes"]}
        with db.session() as session:
            stored=session.get(GenerationTask,task.id)
            if stored is not None:
                stored.payload=task_payload
        task.payload=task_payload
    elif payload.kind == "selfie":
        task_payload = prepare_selfie_payload(db, user, payload.payload, task.id)
        with db.session() as session:
            stored = session.get(GenerationTask, task.id)
            if stored is not None:
                stored.payload = task_payload
        task.payload = task_payload
    elif payload.kind == "image" and payload.payload.get("asset_ids"):
        task_payload = prepare_image_payload(db, user, payload.payload)
        with db.session() as session:
            stored = session.get(GenerationTask, task.id)
            if stored is not None:
                stored.payload = task_payload
        task.payload = task_payload
    elif payload.kind == "marketplace":
        task_payload = prepare_marketplace_payload(db, user, payload.payload, task.id)
        with db.session() as session:
            stored = session.get(GenerationTask, task.id)
            if stored is not None:
                stored.payload = task_payload
        task.payload = task_payload
    elif payload.kind == "video":
        task_payload = prepare_video_payload(
            db,
            user,
            payload.payload,
            task.id,
            getattr(http_request.app.state.config, "data_dir", os.getenv("DATA_DIR", "/tmp/neyronix-data")),
        )
        with db.session() as session:
            stored = session.get(GenerationTask, task.id)
            if stored is not None:
                stored.payload = task_payload
        task.payload = task_payload
    elif payload.kind == "audio":
        task_payload = prepare_music_payload(user, payload.payload, task.id)
        with db.session() as session:
            stored = session.get(GenerationTask, task.id)
            if stored is not None:
                stored.payload = task_payload
        task.payload = task_payload
    try:
        if reserve_owner_pilot(db,user.id,http_request.app.state.config.bot_token,task.id,credits,unlimited):
            task=queue_owner_task(db,task.id,user.id)
            if http_request.app.state.run_tasks and task.state is TaskState.QUEUED:
                background_tasks.add_task(run_generation_task,task.id,db,http_request.app.state.providers)
            return {"id":task.id,"state":task.state.value,"kind":task.kind}
    except InsufficientCredits as exc:
        raise HTTPException(402,str(exc)) from exc
    except (WalletUnavailable, EntitlementUnavailable) as exc:
        raise HTTPException(503,str(exc)) from exc
    credit_service = CreditService(db)
    existing_reservation = credit_service.reservation_for_task(task.id)
    already_reserved = existing_reservation is not None and existing_reservation.state.value == "reserved"
    if not already_reserved:
        available = credit_service.balance(user.id)
        if credits and available < credits:
            service.discard_unreserved_draft(task.id)
            raise HTTPException(
                status_code=402,
                detail=f"Недостаточно кредитов: нужно {credits}, доступно {available}. Пополните баланс WebApp.",
            )
    try:
        credit_service.reserve(user.id, task.id, credits, allow_zero=unlimited)
    except InsufficientCredits as exc:
        available = credit_service.balance(user.id)
        service.discard_unreserved_draft(task.id)
        raise HTTPException(
            status_code=402,
            detail=f"Недостаточно кредитов: нужно {credits}, доступно {available}. Пополните баланс WebApp.",
        ) from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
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


def public_task_history(task: GenerationTask) -> dict:
    payload = task.payload if isinstance(task.payload, dict) else {}
    prompt = user_query(payload) if task.kind=="text" else payload.get("prompt")
    model_id = payload.get("model_id")
    return {
        "id": task.id,
        "kind": task.kind,
        "state": task.state.value,
        "result": public_task_result(task),
        "error": task.error,
        "prompt": prompt if isinstance(prompt, str) else None,
        "model_id": model_id if isinstance(model_id, str) else None,
        "work_workflow": payload.get("work_workflow") if isinstance(payload.get("work_workflow"), str) else None,
        "assistant_mode": payload.get("assistant_mode") if task.kind=="text" else None,
        "parent_task_id": payload.get("parent_task_id") if task.kind=="text" else None,
        "created_at": task.created_at.isoformat() if task.created_at else None,
    }


@router.get("/tasks")
def list_tasks(user: User = Depends(get_current_user), db: Database = Depends(get_database)):
    return [public_task_history(task) for task in TaskService(db).list_tasks(user.id)]


@router.get("/tasks/{task_id}")
def get_task(
    task_id: str,
    background_tasks: BackgroundTasks,
    http_request: Request,
    user: User = Depends(get_current_user),
    db: Database = Depends(get_database),
):
    try:
        task = TaskService(db).get_task(task_id, user.id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Task not found") from exc
    payload = task.payload if isinstance(task.payload, dict) else {}
    progress = payload.get("provider_progress")
    has_provider_task = (
        isinstance(progress, dict)
        and bool(str(progress.get("provider_task_id") or "").strip())
    )
    is_stale = (
        task.updated_at is not None
        and as_utc(task.updated_at)
        <= utcnow() - timedelta(seconds=provider_task_recovery_stale_seconds(task))
    )
    if (
        http_request.app.state.run_tasks
        and (task.kind in {"marketplace", "audio", "video_continue", "video", "video_translate_lipsync", "video_lipsync", "talking_avatar", "character_video", "character_anchor", "music_clip"} or (isinstance(task.result,dict) and any(k in task.result for k in ("_media_pending","_wallet_failure"))))
        and task.state is TaskState.RUNNING
        and has_provider_task
        and is_stale
    ):
        background_tasks.add_task(
            run_generation_task,
            task.id,
            db,
            http_request.app.state.providers,
            True,
        )
    if http_request.app.state.run_tasks and task.state is TaskState.QUEUED and get_intent(db,task.id) is not None:
        background_tasks.add_task(run_generation_task,task.id,db,http_request.app.state.providers)
    return {
        **public_task_history(task),
        "provider": task.provider,
    }


def _photo_file(db,task_id,uid):
    try:
        task=TaskService(db).get_task(task_id,uid)
    except KeyError as exc:
        raise HTTPException(404,"Image task not found") from exc
    if task.kind!="image" or task.state is not TaskState.COMPLETED:
        raise HTTPException(409,"Image not ready")
    from app.services.durable_media import root
    result=task.result if isinstance(task.result,dict) else {}
    raw=result.get("image_path")
    expected=root()/"generated"/str(uid)/(task.id+".png")
    if not isinstance(raw,str) or Path(raw).resolve()!=expected.resolve() or not ensure_local(expected,uid):
        raise HTTPException(404,"Stored image unavailable")
    return FileResponse(expected,media_type="image/png",filename=f"neyronix-{task.id}.png",headers={"Cache-Control":"private, no-store","X-Content-Type-Options":"nosniff"})

@router.get("/tasks/{task_id}/image")
def get_task_image(task_id:str,user:User=Depends(get_current_user),db:Database=Depends(get_database)):
    return _photo_file(db,task_id,user.id)

def _photo_signature(encoded,secret):
    import hmac,hashlib
    return hmac.new(secret.encode(),("photo-download-v1."+encoded).encode(),hashlib.sha256).hexdigest()

@router.post("/tasks/{task_id}/image/download-link")
def photo_download_link(task_id:str,request:Request,user:User=Depends(get_current_user),db:Database=Depends(get_database)):
    import base64,json,time
    from urllib.parse import urlencode
    _photo_file(db,task_id,user.id)
    encoded=base64.urlsafe_b64encode(json.dumps({"task":task_id,"sub":user.id,"exp":int(time.time())+300},separators=(",",":")).encode()).decode().rstrip("=")
    token=encoded+"."+_photo_signature(encoded,request.app.state.token_secret)
    url=request.url_for("photo_download_file",task_id=task_id)
    if url.scheme!="https" and url.hostname not in {"localhost","127.0.0.1"}:
        url=url.replace(scheme="https")
    return {"url":f"{url}?{urlencode({'token':token})}","file_name":f"neyronix-{task_id}.png","expires_in":300}

@router.get("/tasks/{task_id}/image/file",name="photo_download_file")
def photo_download_file(task_id:str,token:str,request:Request,db:Database=Depends(get_database)):
    import base64,json,time,hmac
    try:
        if len(token)>2048:
            raise ValueError("Invalid token")
        encoded,sig=token.split(".",1)
        if not hmac.compare_digest(sig,_photo_signature(encoded,request.app.state.token_secret)):
            raise ValueError("Invalid signature")
        claims=json.loads(base64.urlsafe_b64decode(encoded+"="*(-len(encoded)%4)))
        if claims["task"]!=task_id or type(claims["sub"]) is not int or int(claims["exp"])<=int(time.time()):
            raise ValueError("Invalid claims")
    except (ValueError,TypeError,KeyError) as exc:
        raise HTTPException(403,"Invalid or expired download") from exc
    return _photo_file(db,task_id,claims["sub"])

@router.get("/tasks/{task_id}/video")
def get_task_video(
    task_id: str,
    http_request: Request,
    user: User = Depends(get_current_user),
    db: Database = Depends(get_database),
):
    try:
        task = TaskService(db).get_task(task_id, user.id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Task not found") from exc
    if task.kind not in {"video", "video_continue", "video_dub", "video_translate_lipsync", "video_lipsync", "talking_avatar", "character_video", "music_clip"} or task.state is not TaskState.COMPLETED:
        raise HTTPException(status_code=409, detail="Video result is not ready")
    result = task.result if isinstance(task.result, dict) else {}
    raw_path = str(result.get("video_path") or "").strip()
    if not raw_path:
        raise HTTPException(status_code=404, detail="Stored video result is unavailable")
    media_path = Path(raw_path).resolve()
    data_root = Path(
        getattr(http_request.app.state.config, "data_dir", os.getenv("DATA_DIR", "/tmp/neyronix-data"))
    ).resolve()
    try:
        media_path.relative_to(data_root)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="Stored video result is unavailable") from exc
    if not ensure_local(media_path,user.id):
        raise HTTPException(status_code=404, detail="Stored video result is unavailable")
    return FileResponse(media_path, media_type="video/mp4", filename=f"neyronix-{task.id}.mp4")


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
    if paid_enabled() or get_intent(db,task.id) is not None or task.kind in {"audio","image","selfie","talking_avatar","video_translate_lipsync","video_lipsync","music_clip"} | KINDS:
        raise HTTPException(409,"Создайте новую задачу с отдельным подтверждением")
    provider = get_provider(http_request, task.kind, task.payload)
    if not provider_is_available(provider):
        raise HTTPException(status_code=503, detail=f"Provider for {task.kind} is not configured")
    estimate = provider.estimate_cost(ProviderRequest(task.kind, task.payload))
    media_size = None
    if task.kind == "video_continue":
        from app.providers.video_continue import canvas_size
        try:
            source = resolve_work_input(db,user.id,task.kind,{k:v for k,v in task.payload.items() if k != "provider_progress"})
            media_size = "x".join(map(str, canvas_size(source_meta(source["path"]))))
        except (ValueError, OSError) as exc:
            raise HTTPException(422, "Исходное видео недоступно для повторного расчёта") from exc
    credits, unlimited = confirmed_price(db, user, http_request, estimate, provider=provider,
                                        kind=task.kind, payload=task.payload, media_size=media_size)
    if task.kind=="text" and needs_search(task.payload):
        if task.payload.get("work_workflow") in {"presentation","catalog"}:
            raise HTTPException(422,"Сначала получите интернет-сводку, затем используйте её как данные презентации.")
        try:
            verify_search_quote(db,user.id,http_request.app.state.config.bot_token,task.payload)
        except PermissionError as exc:
            raise HTTPException(403,str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422,str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(503,str(exc)) from exc
    previous = CreditService(db).reservation_for_task(task.id)
    if previous is None or previous.credits != credits:
        raise HTTPException(409, "Тариф изменился. Рассчитайте стоимость новой задачи.")
    try:
        CreditService(db).reserve(user.id, task.id, credits, allow_zero=unlimited)
        task = TaskService(db).transition(task.id, TaskState.QUEUED)
    except InsufficientCredits as exc:
        raise HTTPException(status_code=402, detail="Not enough credits") from exc
    if http_request.app.state.run_tasks:
        background_tasks.add_task(run_generation_task, task.id, db, http_request.app.state.providers)
    return {"id": task.id, "state": task.state.value, "kind": task.kind}
