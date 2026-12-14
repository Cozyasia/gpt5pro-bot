import logging
import re
import os
from pathlib import Path

from app.db import Database
from app.models import CreditLedgerEntry, CreditReservation, GenerationTask, ReservationState, TaskState, utcnow
from app.providers.comet import CometVideoTaskPending, CometVideoSubmissionUnknown
from app.providers.suno import SunoTaskPending
from app.providers.base import ProviderAdapter, ProviderRequest
from app.services.model_catalog import get_model_definition
from app.services.tasks import TaskService
from app.services.work_inputs import resolve_work_input
from app.services.shared_wallet import get_intent, settle_intent, WalletUnavailable
from app.services.live_research import needs_search, prepare_research, append_sources
from app.providers.avatar import resolve_avatar_input, telegram_id
from app.services.telegram_entitlements import has_owner_unlimited
from app.providers.character import resolve_character, KINDS
from app.providers.music_clip import resolve_clip
from app.services.durable_media import enabled as durable_enabled, ensure_local, media_paths, persist_output, StorageUnavailable
from sqlalchemy import select

log = logging.getLogger(__name__)


def run_generation_task(
    task_id: str,
    db: Database,
    providers: dict[str, ProviderAdapter],
    allow_stale_recovery: bool = False,
) -> None:
    service = TaskService(db)
    task = service.claim(task_id)
    if task is None and allow_stale_recovery:
        task = service.claim_stale_running(task_id)
    if task is None:
        return
    # Settlement recovery runs before selecting or invoking any AI provider.
    if isinstance(task.result,dict) and "_wallet_failure" in task.result:
        _settle_failure(db,task.id,task.result["_wallet_failure"],task.provider or "unknown")
        return
    if isinstance(task.result,dict) and "_media_pending" in task.result:
        _persist_and_settle(db,task,task.result["_media_pending"],task.provider or "unknown")
        return
    model_id = str(task.payload.get("model_id") or "")
    definition = get_model_definition(model_id)
    provider = providers.get(definition.provider_kind) if definition is not None else None
    if provider is None:
        provider = providers.get(f"comet_{task.kind}") if model_id.startswith("comet:") else None
    provider = provider or providers.get(task.kind)
    if provider is None:
        _settle_failure(db, task.id, f"No provider for task kind: {task.kind}", "unavailable")
        return
    try:
        for path in ([task.payload.get('reference_path')] + list(task.payload.get('reference_paths') or []) + ([task.payload.get('image_path')] if task.kind=='medical_image' else [])):
            if path and not ensure_local(path,task.user_id):
                raise ValueError('Исходный файл недоступен')
        on_update = None
        if (task.kind == "marketplace" and str(task.payload.get("output") or "") == "video") or task.kind in {"audio", "video", "video_continue", "video_translate_lipsync", "video_lipsync", "talking_avatar", "character_anchor", "character_video", "music_clip"}:
            on_update = lambda progress: _persist_provider_progress(db, task.id, progress)
        provider_payload = task.payload
        if task.kind=="text":
            from app.services.text_context import resolve_context
            context=resolve_context(db,task.user_id,task.payload)
            if context:
                provider_payload={**task.payload,"_text_context":context}
        if task.kind=="music_clip":
            provider_payload=dict(task.payload)
            inputs=resolve_clip(db,task.user_id,{k:v for k,v in task.payload.items() if k not in {'provider_progress','_clip_hashes'}})
            if inputs["hashes"]!=task.payload.get("_clip_hashes"):
                raise ValueError("Исходные файлы изменились")
            if not task.payload.get("provider_progress") and not has_owner_unlimited(db,task.user_id,provider.token):
                raise ValueError("Закрытый тест доступен только владельцу")
            provider_payload["_clip_inputs"]=inputs
            provider_payload["_clip_output"]=str(Path(os.getenv("DATA_DIR","/tmp/neyronix-data"))/"generated"/str(task.user_id)/f"{task.id}.mp4")
        if task.kind in KINDS:
            provider_payload=dict(task.payload)
            inputs=resolve_character(db,task.user_id,task.kind,{k:v for k,v in task.payload.items() if k not in {'provider_progress','_character_hashes'}})
            if inputs['input_hashes']!=task.payload.get('_character_hashes'):
                raise ValueError('Исходные файлы изменились; рассчитайте новую задачу')
            if not task.payload.get('provider_progress') and not has_owner_unlimited(db,task.user_id,provider.token):
                raise ValueError('Закрытый тест доступен только владельцу')
            provider_payload['_character_inputs']=inputs
            provider_payload['_character_output']=str(Path(os.getenv('DATA_DIR','/tmp/neyronix-data'))/'generated'/str(task.user_id)/(task.id+('.jpg' if task.kind=='character_anchor' else '.mp4')))
            provider_payload['_character_telegram_id']=telegram_id(db,task.user_id)
        if task.kind == 'talking_avatar':
            provider_payload = dict(task.payload)
            provider_payload['_avatar_sources'] = resolve_avatar_input(db,task.user_id,{k:v for k,v in task.payload.items() if k!='provider_progress'})
            provider_payload['_avatar_output'] = str(Path(os.getenv('DATA_DIR','/tmp/neyronix-data'))/'generated'/str(task.user_id)/f'{task.id}.mp4')
            provider_payload['_avatar_telegram_user_id'] = telegram_id(db,task.user_id)
        if task.kind in {"work_analysis", "work_speech", "video_continue", "video_dub", "video_translate_lipsync", "video_lipsync"}:
            source = resolve_work_input(db, task.user_id, task.kind, {key: value for key, value in task.payload.items() if key != "provider_progress"})
            provider_payload = dict(task.payload)
            provider_payload["_work_source"] = source
            if task.kind in {"video_dub","video_translate_lipsync","video_lipsync"}:
                if getattr(provider,"owner_pilot",False) and not task.payload.get("provider_progress"):
                    token=os.getenv("BOT_TOKEN") or os.getenv("TELEGRAM_BOT_TOKEN") or ""
                    if not has_owner_unlimited(db,task.user_id,token):
                        raise ValueError("Закрытый тест Kling доступен только владельцу")
                provider_payload["_translation_source"] = source["path"]
                provider_payload["_translation_output"] = str(Path(os.getenv("DATA_DIR", "/tmp/neyronix-data")) / "generated" / str(task.user_id) / f"{task.id}.mp4")
            if task.kind == "video_continue":
                provider_payload["_continue_source"] = source["path"]
                provider_payload["_continue_output"] = str(Path(os.getenv("DATA_DIR", "/tmp/neyronix-data")) / "generated" / str(task.user_id) / f"{task.id}.mp4")
            if task.kind == "work_speech" and task.payload.get("operation") == "synthesize":
                provider_payload["_work_output"] = str(Path(os.getenv("DATA_DIR", "/tmp/neyronix-data")) / "generated" / str(task.user_id) / f"{task.id}.mp3")
        research_sources=None
        if task.kind=="text" and needs_search(task.payload):
            provider_payload,research_sources=prepare_research(db,task.user_id,task.payload)
        result = provider.create(
            ProviderRequest(
                kind=task.kind,
                payload=provider_payload,
                on_provider_update=on_update,
            )
        )
    except CometVideoSubmissionUnknown as exc:
        with db.session() as session:
            unresolved = session.get(GenerationTask, task.id)
            if unresolved is not None and unresolved.state is TaskState.RUNNING:
                unresolved.error = str(exc)
                unresolved.provider = provider.capabilities().provider_name
                unresolved.updated_at = utcnow()
        return
    except (CometVideoTaskPending, SunoTaskPending) as exc:
        _settle_pending(db, task.id, exc, provider.capabilities().provider_name)
        return
    except Exception as exc:
        log.error(
            "Generation task failed: task_id=%s provider=%s exception=%s",
            task.id,
            provider.capabilities().provider_name,
            type(exc).__name__,
        )
        safe_error = str(exc) if task.kind not in {"work_analysis", "work_speech"} or isinstance(exc, ValueError) else "Не удалось обработать файл или выполнить запрос к модели. Кредиты не списаны."
        _settle_failure(db, task.id, safe_error, provider.capabilities().provider_name)
        return
    try:
        output=append_sources(result.output,research_sources,provider_payload.get('_research_scope')) if research_sources else result.output
        if task.kind=="image" and not model_id.startswith("comet:") and getattr(getattr(provider,"client",None),"model",None)=="gpt-image-2.6-flare":
            from app.services.photo_delivery import persist_native_image
            output=persist_native_image(output,task.user_id,task.id,provider.client.model)
    except (ValueError,OSError) as exc:
        _settle_failure(db,task.id,"Не удалось подготовить результат изображения. Кредиты не списаны." if task.kind=="image" else str(exc),provider.capabilities().provider_name)
        return
    _persist_and_settle(db,task,output,provider.capabilities().provider_name)


def _persist_and_settle(db,task,output,provider_name):
    needs_media=durable_enabled() and bool(media_paths(output))
    if needs_media or get_intent(db,task.id) is not None:
        with db.session() as session:
            stored=session.get(GenerationTask,task.id)
            if stored is None or stored.state is not TaskState.RUNNING:
                return
            stored.result={'_media_pending':output}
            stored.provider=provider_name
            payload=dict(stored.payload or {})
            previous=payload.get('provider_progress') or {}
            payload['provider_progress']={**previous,'provider_task_id':previous.get('provider_task_id') or task.id,'status':'persisting_media'}
            stored.payload=payload
            stored.updated_at=utcnow()
        try:
            if needs_media:
                persist_output(output,task.user_id)
        except (StorageUnavailable,ValueError,OSError) as exc:
            with db.session() as session:
                stored=session.get(GenerationTask,task.id)
                if stored is not None and stored.state is TaskState.RUNNING:
                    stored.error='Результат создан; сохранение на диск ещё не подтверждено. Повторный запуск модели заблокирован.'
                    stored.updated_at=utcnow()
            return
    _settle_success(db,task.id,output,provider_name)


def _settle_success(db: Database, task_id: str, output: object, provider_name: str) -> None:
    intent = get_intent(db,task_id)
    if intent is not None:
        # Output must already be durably staged before crossing the wallet boundary.
        with db.session() as session:
            task=session.get(GenerationTask,task_id)
            if task is None or task.state is not TaskState.RUNNING:
                return
            if not isinstance(task.result,dict) or "_media_pending" not in task.result:
                raise RuntimeError("Shared wallet output must be staged before settlement")
        try:
            settle_intent(db,task_id,True)
        except WalletUnavailable:
            _wallet_wait(db,task_id)
            return
    with db.session() as session:
        task = session.get(GenerationTask, task_id)
        if task is None or task.state is not TaskState.RUNNING:
            return
        task.state = TaskState.COMPLETED
        task.result = output
        task.provider = provider_name
        task.error = None
        reservation = session.scalar(select(CreditReservation).where(CreditReservation.task_id == task_id))
        if reservation is not None and reservation.state is ReservationState.RESERVED:
            session.add(CreditLedgerEntry(user_id=reservation.user_id, task_id=task_id, kind="generation_shared" if intent is not None and intent.credits>0 else "generation_unlimited" if reservation.credits == 0 else "generation", amount=-reservation.credits, reference_key=f"capture:{reservation.id}"))
            reservation.state = ReservationState.CAPTURED


def _wallet_wait(db,task_id):
    with db.session() as session:
        task=session.get(GenerationTask,task_id)
        if task is not None and task.state is TaskState.RUNNING:
            task.error="Ожидается сверка кошелька. Повторный запуск генерации заблокирован."
            task.updated_at=utcnow()


def _settle_failure(db: Database, task_id: str, error: str, provider_name: str) -> None:
    if get_intent(db,task_id) is not None:
        with db.session() as session:
            task=session.get(GenerationTask,task_id)
            if task is None or task.state is not TaskState.RUNNING:
                return
            task.result={"_wallet_failure":error[:500]}
            task.provider=provider_name
            payload=dict(task.payload or {})
            previous=payload.get("provider_progress") or {}
            payload["provider_progress"]={**previous,"provider_task_id":previous.get("provider_task_id") or task.id,"status":"settling_wallet"}
            task.payload=payload
            task.updated_at=utcnow()
        try:
            settle_intent(db,task_id,False)
        except WalletUnavailable:
            _wallet_wait(db,task_id)
            return
    with db.session() as session:
        task = session.get(GenerationTask, task_id)
        if task is None or task.state is not TaskState.RUNNING:
            return
        task.state = TaskState.RETRYABLE
        task.result = None
        task.error = error[:500]
        task.provider = provider_name
        reservation = session.scalar(select(CreditReservation).where(CreditReservation.task_id == task_id))
        if reservation is not None and reservation.state is ReservationState.RESERVED:
            reservation.release_reason = error[:200]
            reservation.state = ReservationState.RELEASED


def _persist_provider_progress(db: Database, task_id: str, progress: dict[str, str]) -> None:
    provider_task_id = str(progress.get("provider_task_id") or "").strip()
    if not provider_task_id:
        return
    status = str(progress.get("status") or "processing")[:40]
    status_changed = False
    with db.session() as session:
        task = session.get(GenerationTask, task_id)
        if task is None or task.state is not TaskState.RUNNING:
            return
        payload = dict(task.payload or {})
        previous = payload.get("provider_progress")
        previous = previous if isinstance(previous, dict) else {}
        status_changed = (
            str(previous.get("provider_task_id") or "") != provider_task_id
            or str(previous.get("status") or "") != status
        )
        checkpoint=progress.get("checkpoint") or previous.get("checkpoint")
        payload["provider_progress"] = {
            "provider_task_id": provider_task_id,
            "status": status,
        }
        if isinstance(checkpoint,str) and re.fullmatch(r"[a-f0-9]{64}",checkpoint):
            payload["provider_progress"]["checkpoint"]=checkpoint
        task.payload = payload
        task.updated_at = utcnow()
    if status_changed:
        log.info(
            "Provider progress saved: task_id=%s provider_task_id=%s status=%s",
            task_id,
            provider_task_id,
            status,
        )


def _settle_pending(
    db: Database,
    task_id: str,
    error: CometVideoTaskPending | SunoTaskPending,
    provider_name: str,
) -> None:
    if not str(error.provider_task_id or "").strip():
        _settle_failure(db, task_id, str(error), provider_name)
        return
    try:
        _persist_provider_progress(
            db,
            task_id,
            {
                "provider_task_id": error.provider_task_id,
                "status": error.status,
            },
        )
    except Exception as persist_error:
        log.error(
            "Could not persist unresolved provider task: task_id=%s exception=%s",
            task_id,
            type(persist_error).__name__,
        )
    with db.session() as session:
        task = session.get(GenerationTask, task_id)
        if task is None or task.state is not TaskState.RUNNING:
            return
        task.provider = provider_name
        task.error = str(error)[:500]
        task.updated_at = utcnow()
    log.warning(
        "Provider task remains unresolved; credits stay reserved: task_id=%s provider_task_id=%s status=%s",
        task_id,
        error.provider_task_id,
        error.status,
    )
