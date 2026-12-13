"""Shared validation for Work file/speech requests; never accept client file paths."""
import os
from pathlib import Path
from app.services.durable_media import ensure_local

from app.models import Asset
from app.providers.work_tools import AUDIO_TYPES, DOC_TYPES, IMAGE_TYPES, MAX_FILE


def resolve_work_input(db, user_id, kind, payload):
    if not isinstance(payload, dict):
        raise ValueError("Некорректный запрос")
    allowed = {"prompt", "asset_ids", "operation", "work_workflow"} | ({"consent"} if kind in {"video_lipsync","video_translate_lipsync"} else set())
    if set(payload) - allowed:
        raise ValueError("Недопустимые параметры запроса")
    ids = payload.get("asset_ids", [])
    if not isinstance(ids, list) or len(ids) > 1 or any(not isinstance(i, str) or not 1 <= len(i) <= 64 for i in ids):
        raise ValueError("Загрузите один исходный файл")
    prompt = payload.get("prompt", "")
    if not isinstance(prompt, str):
        raise ValueError("Некорректный текст")
    if kind == "work_analysis":
        if payload.get("work_workflow") not in {None,"analysis_file","study_file"}:
            raise ValueError("Неизвестный сценарий анализа файла")
        if len(ids) != 1 or not prompt.strip() or len(prompt) > 4000:
            raise ValueError("Загрузите один файл и укажите вопрос до 4000 символов")
        mimes = set(DOC_TYPES) | IMAGE_TYPES
    elif kind == "video_lipsync":
        if len(ids)!=1 or not 1<=len(prompt.strip())<=250 or payload.get("consent") is not True:
            raise ValueError("Загрузите MP4, введите текст до 250 символов и подтвердите права")
        mimes={"video/mp4"}
    elif kind in {"video_dub", "video_translate_lipsync"}:
        if kind=="video_translate_lipsync" and payload.get("consent") is not True:
            raise ValueError("Подтвердите право изменять видео и речь")
        if len(ids) != 1 or payload.get("operation") not in {"ru","en","th","es"} or prompt:
            raise ValueError("Загрузите MP4 и выберите язык перевода")
        mimes = {"video/mp4"}
    elif kind == "video_continue":
        if len(ids) != 1 or not prompt.strip() or len(prompt) > 4000:
            raise ValueError("Загрузите один MP4 и опишите продолжение")
        mimes = {"video/mp4"}
    elif kind == "work_speech":
        operation = payload.get("operation")
        if operation == "synthesize":
            if ids or not prompt.strip() or len(prompt) > 4000:
                raise ValueError("Введите текст до 4000 символов без вложений")
            return None
        if operation != "transcribe" or len(ids) != 1 or prompt:
            raise ValueError("Загрузите одну аудиозапись для распознавания")
        mimes = AUDIO_TYPES
    else:
        raise ValueError("Неизвестный сценарий")
    with db.session() as session:
        asset = session.get(Asset, ids[0])
        if asset is None or asset.user_id != user_id or not asset.uploaded_at or not asset.storage_path:
            raise ValueError("Исходный файл не найден или не загружен")
        limit = 25_000_000 if kind in {"video_continue","video_dub","video_translate_lipsync","video_lipsync"} else MAX_FILE
        if asset.mime_type not in mimes or not 0 < asset.size_bytes <= limit:
            raise ValueError(f"Недопустимый формат или размер файла (до {limit//1_000_000} МБ)")
        root = Path(os.getenv("DATA_DIR", "/tmp/neyronix-data")).resolve()
        path = Path(asset.storage_path).resolve()
        if not path.is_relative_to(root / "assets" / str(user_id)) or not ensure_local(path,user_id):
            raise ValueError("Исходный файл недоступен. Загрузите его снова.")
        if path.stat().st_size != asset.size_bytes:
            raise ValueError("Размер сохранённого файла не совпадает. Загрузите его снова.")
        return {"path": str(path), "mime": asset.mime_type}
