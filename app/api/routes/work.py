import base64
import hashlib
import hmac
import json
import time
from functools import lru_cache
from pathlib import Path
from app.services.durable_media import ensure_local
from urllib.parse import urlencode
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response, FileResponse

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
                if not path.is_relative_to(root) or not ensure_local(path,user_id):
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


@lru_cache(maxsize=1)
def _analysis_smoke():
    import io
    from tempfile import TemporaryDirectory
    from docx import Document
    from openpyxl import Workbook
    from PIL import Image
    from app.providers.work_tools import extract_work_document, normalized_image
    from app.services.work_deck import parse_deck, render_deck
    results = {}
    try:
        results["txt"] = "Русский" in extract_work_document("Русский текст".encode(), "text/plain")
        results["csv"] = "123" in extract_work_document(b"Name;Value\nExample;123", "text/csv")
        doc = Document()
        doc.add_paragraph("Договор")
        doc.add_table(rows=1, cols=1).cell(0, 0).text = "Сумма"
        out = io.BytesIO()
        doc.save(out)
        results["docx"] = "Сумма" in extract_work_document(out.getvalue(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
        workbook = Workbook()
        workbook.active.title = "Отчёт"
        workbook.active.append(["Выручка", 12000])
        out = io.BytesIO()
        workbook.save(out)
        workbook.close()
        results["xlsx"] = "12000" in extract_work_document(out.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        pdf = render_deck(parse_deck({"slides": [{"title":"Проверка","bullets":["Русский текст"],"photo":None}]}), [], "pdf")
        results["pdf"] = "Русский текст" in extract_work_document(pdf, "application/pdf")
        with TemporaryDirectory() as tmp:
            image = Path(tmp) / "sample.png"
            Image.new("RGB", (240,160), "#1679a6").save(image)
            results["image"] = bool(normalized_image(image))
    except Exception:
        pass
    return results


@router.get("/tools-status")
def tools_status(request: Request):
    formats = _analysis_smoke()
    analysis = request.app.state.providers.get("work_analysis")
    speech = request.app.state.providers.get("work_speech")
    return {"formats": formats, "analysis": bool(analysis and analysis.available) and all(formats.get(k) for k in ("pdf","docx","xlsx","csv","txt","image")),
            "speech": bool(speech and speech.available)}


def _speech_file(task_id, request, user_id, db):
    try:
        task = TaskService(db).get_task(task_id, user_id)
    except KeyError as exc:
        raise HTTPException(404, "Задача не найдена") from exc
    if task.kind != "work_speech" or task.state is not TaskState.COMPLETED:
        raise HTTPException(409, "Озвучивание ещё не готово")
    result = task.result if isinstance(task.result, dict) else {}
    path = Path(str(result.get("audio_path") or "")).resolve()
    root = Path(request.app.state.storage_dir).resolve()
    if not path.is_relative_to(root / "generated" / str(user_id)) or not ensure_local(path,user_id) or path.suffix != ".mp3":
        raise HTTPException(404, "Аудиофайл недоступен")
    return path


@router.get("/tasks/{task_id}/speech")
def stream_speech(task_id: str, request: Request, user: User = Depends(get_current_user), db: Database = Depends(get_database)):
    return FileResponse(_speech_file(task_id, request, user.id, db), media_type="audio/mpeg", headers={"Cache-Control":"private, no-store"})


@router.post("/tasks/{task_id}/speech/download-link")
def speech_download_link(task_id: str, request: Request, user: User = Depends(get_current_user), db: Database = Depends(get_database)):
    _speech_file(task_id, request, user.id, db)
    encoded = base64.urlsafe_b64encode(json.dumps({"task": task_id, "fmt": "mp3", "sub": user.id, "exp": int(time.time()) + 300}, separators=(",",":")).encode()).decode().rstrip("=")
    token = encoded + "." + _download_signature(encoded, request.app.state.token_secret)
    url = request.url_for("work_speech_file", task_id=task_id)
    if url.scheme != "https" and url.hostname not in {"localhost", "127.0.0.1"}:
        url = url.replace(scheme="https")
    return {"url": f"{url}?{urlencode({'token': token})}", "file_name": f"neyronix-{task_id}.mp3", "expires_in": 300}


@router.get("/tasks/{task_id}/speech/file", name="work_speech_file")
def download_speech(task_id: str, token: str, request: Request, db: Database = Depends(get_database)):
    try:
        if len(token) > 2048:
            raise ValueError("invalid token")
        encoded, signature = token.split(".", 1)
        if not hmac.compare_digest(signature, _download_signature(encoded, request.app.state.token_secret)):
            raise ValueError("invalid signature")
        claims = json.loads(base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)))
        if claims["task"] != task_id or claims["fmt"] != "mp3" or int(claims["exp"]) <= int(time.time()):
            raise ValueError("invalid claims")
        user_id = int(claims["sub"])
    except (ValueError, KeyError, TypeError) as exc:
        raise HTTPException(403, "Ссылка недействительна или устарела") from exc
    return FileResponse(_speech_file(task_id, request, user_id, db), media_type="audio/mpeg", filename=f"neyronix-{task_id}.mp3",
                        headers={"Cache-Control":"private, no-store", "X-Content-Type-Options":"nosniff", "Access-Control-Allow-Origin":"https://web.telegram.org"})


@lru_cache(maxsize=1)
def _continuation_smoke():
    from tempfile import TemporaryDirectory
    from app.providers.video_continue import run_checked, source_meta, extract_frame, join, canvas_size
    try:
        with TemporaryDirectory() as tmp:
            a,b,frame,out=[Path(tmp)/name for name in ("source.mp4","next.mp4","last.jpg","final.mp4")]
            run_checked("-v","error","-f","lavfi","-i","color=c=blue:s=180x320:r=24","-f","lavfi","-i","sine=frequency=440:sample_rate=48000","-t","2","-c:v","libx264","-threads","1","-pix_fmt","yuv420p","-c:a","aac",a)
            run_checked("-v","error","-f","lavfi","-i","color=c=red:s=320x180:r=24","-t","4","-c:v","libx264","-threads","1","-pix_fmt","yuv420p",b)
            meta=source_meta(a)
            extract_frame(a,frame,meta)
            final=join(a,b,out)
            return {"frame":frame.stat().st_size>100,"portrait":canvas_size(meta)==(720,1280) and final["width"]<final["height"],
                    "assembly":abs(final["seconds"]-6)<.35,"audio":final["audio"]}
    except Exception:
        return {"frame":False,"portrait":False,"assembly":False,"audio":False}


@router.get("/video-status")
def video_status(request: Request):
    checks=_continuation_smoke()
    provider=request.app.state.providers.get("video_continue")
    return {"continuation":bool(provider and provider.available) and all(checks.values()),"checks":checks}


def _video_file(task_id, request, user_id, db):
    try:
        task=TaskService(db).get_task(task_id,user_id)
    except KeyError as exc:
        raise HTTPException(404,"Видео не найдено") from exc
    if task.kind not in {"video","video_continue","video_dub","video_translate_lipsync","video_lipsync","talking_avatar","character_video","music_clip"} or task.state is not TaskState.COMPLETED:
        raise HTTPException(409,"Видео ещё не готово")
    result=task.result if isinstance(task.result,dict) else {}
    path=Path(str(result.get("video_path") or "")).resolve()
    root=Path(request.app.state.storage_dir).resolve()
    if not path.is_relative_to(root/"generated"/str(user_id)) or not path.is_file() or path.suffix!=".mp4":
        raise HTTPException(404,"Сохранённый MP4 недоступен")
    return path


@router.post("/tasks/{task_id}/video/download-link")
def video_download_link(task_id: str,request:Request,user:User=Depends(get_current_user),db:Database=Depends(get_database)):
    _video_file(task_id,request,user.id,db)
    encoded=base64.urlsafe_b64encode(json.dumps({"task":task_id,"fmt":"mp4","sub":user.id,"exp":int(time.time())+300},separators=(",",":")).encode()).decode().rstrip("=")
    token=encoded+"."+_download_signature(encoded,request.app.state.token_secret)
    url=request.url_for("work_video_file",task_id=task_id)
    if url.scheme!="https" and url.hostname not in {"localhost","127.0.0.1"}:
        url=url.replace(scheme="https")
    return {"url":f"{url}?{urlencode({'token':token})}","file_name":f"neyronix-{task_id}.mp4","expires_in":300}


@router.get("/tasks/{task_id}/video/file",name="work_video_file")
def download_video_file(task_id:str,token:str,request:Request,db:Database=Depends(get_database)):
    try:
        if len(token)>2048:
            raise ValueError("invalid token")
        encoded,signature=token.split(".",1)
        if not hmac.compare_digest(signature,_download_signature(encoded,request.app.state.token_secret)):
            raise ValueError("invalid signature")
        claims=json.loads(base64.urlsafe_b64decode(encoded+"="*(-len(encoded)%4)))
        if claims["task"]!=task_id or claims["fmt"]!="mp4" or int(claims["exp"])<=int(time.time()):
            raise ValueError("invalid claims")
        user_id=int(claims["sub"])
    except (ValueError,TypeError,KeyError) as exc:
        raise HTTPException(403,"Ссылка недействительна или устарела") from exc
    return FileResponse(_video_file(task_id,request,user_id,db),media_type="video/mp4",filename=f"neyronix-{task_id}.mp4",
                        headers={"Cache-Control":"private, no-store","X-Content-Type-Options":"nosniff","Access-Control-Allow-Origin":"https://web.telegram.org"})


@lru_cache(maxsize=1)
def _translation_smoke():
    from tempfile import TemporaryDirectory
    from app.providers.video_translation import validate_source, fit_audio, mux, audio_duration
    from app.providers.video_continue import run_checked
    try:
        with TemporaryDirectory() as tmp:
            source,raw,dub,out=[Path(tmp)/name for name in ("source.mp4","raw.mp3","dub.mp3","out.mp4")]
            run_checked("-v","error","-f","lavfi","-i","color=c=blue:s=180x320:r=24","-f","lavfi","-i","sine=frequency=440:sample_rate=48000","-t","3","-c:v","libx264","-threads","1","-pix_fmt","yuv420p","-c:a","aac",source)
            run_checked("-v","error","-f","lavfi","-i","sine=frequency=880:sample_rate=48000","-t","3.6","-c:a","libmp3lame",raw)
            meta=validate_source(source,True)
            silent=Path(tmp)/"silent.mp4"
            run_checked("-v","error","-f","mov","-i",source,"-map","0:v:0","-c:v","copy","-an",silent)
            silent_ok=validate_source(silent,True,require_audio=False)["audio"] is False
            try:
                validate_source(silent,True,require_audio=True)
                rejected_silent=False
            except ValueError:
                rejected_silent=True
            fit_audio(raw,dub,meta["seconds"])
            final=mux(source,dub,out,meta["seconds"])
            return {"source":True,"silent_direct_source":silent_ok and rejected_silent,"timing":abs(audio_duration(dub)-3)<.25,"mux":final["audio"] and abs(final["seconds"]-3)<.35,"portrait":final["width"]<final["height"]}
    except Exception:
        return {"source":False,"timing":False,"mux":False,"portrait":False}


@router.get("/translation-status")
def translation_status(request: Request):
    checks=_translation_smoke()
    dub=request.app.state.providers.get("video_dub")
    lip=request.app.state.providers.get("video_translate_lipsync")
    from app.services.provider_media import security_smoke
    from app.services.telegram_entitlements import call_bridge
    direct=request.app.state.providers.get("video_lipsync")
    owner_pilot=bool(lip and lip.owner_pilot)
    checks.update(security_smoke())
    owner_ready=False
    if owner_pilot:
        try:
            owner_ready=call_bridge(request.app.state.config.bot_token,{"op":"health"}).get("owner_pilot_ready") is True
        except Exception:
            pass
    return {"dub":bool(dub and dub.available) and all(checks.values()),
            "lipsync":bool(lip and lip.available) and all(checks.values()) and (not owner_pilot or owner_ready),
            "direct_lipsync":bool(direct and direct.available and owner_ready) and all(checks.values()),
            "owner_pilot":owner_pilot,"owner_scope_ready":owner_ready,
            "checks":checks,"lipsync_pricing_configured":bool(lip and lip.credits)}


@router.get("/translation-input/{task_id}/{filename}")
def provider_translation_input(task_id:str,filename:str,expires:int,signature:str,request:Request,db:Database=Depends(get_database)):
    import re
    from app.providers.video_translation import input_signature, ASSETS
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}",task_id) or filename not in ASSETS:
        raise HTTPException(404,"Файл не найден")
    now=int(time.time())
    expected=input_signature(request.app.state.token_secret,task_id,filename,expires)
    if expires<=now or expires>now+1800 or len(signature)!=64 or not hmac.compare_digest(signature,expected):
        raise HTTPException(403,"Ссылка недействительна")
    root=Path(request.app.state.storage_dir).resolve()/"translation_inputs"
    path=(root/task_id/filename).resolve()
    if not path.is_relative_to(root):
        raise HTTPException(404,"Файл не найден")
    if not path.is_file():
        try:
            task=TaskService(db).get_task(task_id)
        except KeyError as exc:
            raise HTTPException(404,"Файл не найден") from exc
        if task.kind not in {"video_translate_lipsync","video_lipsync"} or task.state is not TaskState.RUNNING:
            raise HTTPException(404,"Файл не найден")
        path=Path(request.app.state.storage_dir).resolve()/"generated"/str(task.user_id)/(task_id+"-translation")/filename
        if not ensure_local(path,task.user_id):
            raise HTTPException(404,"Файл не найден")
    if path.stat().st_size>50_000_000:
        raise HTTPException(404,"Файл не найден")
    return FileResponse(path,media_type="video/mp4" if filename.endswith(".mp4") else "audio/mpeg",
                        headers={"Cache-Control":"private, no-store","X-Content-Type-Options":"nosniff"})


@router.get("/avatar-status")
def avatar_status(request: Request):
    from app.providers.avatar import relay
    provider=request.app.state.providers.get("talking_avatar")
    try:
        status=relay(request.app.state.config.bot_token,{"op":"health"})
        connected=bool(status.get("ready"))
        checks=status.get("checks",{})
    except Exception:
        connected=False
        checks={}
    return {"ready":bool(provider and provider.available and connected),"owner_pilot":True,"checks":checks}


@router.get("/tasks/{task_id}/character-anchor")
def character_anchor(task_id:str,user:User=Depends(get_current_user),db:Database=Depends(get_database)):
    from app.providers.character import anchor_file
    try:
        _,path=anchor_file(db,user.id,task_id)
    except ValueError as exc:
        raise HTTPException(404,str(exc)) from exc
    return FileResponse(path,media_type="image/jpeg",headers={"Cache-Control":"private, no-store","X-Content-Type-Options":"nosniff"})


@lru_cache(maxsize=1)
def _character_smoke():
    from tempfile import TemporaryDirectory
    from PIL import Image
    from app.providers.character import first_frame,preserve_sound,digest
    from app.providers.video_continue import run_checked
    try:
        with TemporaryDirectory() as tmp:
            source,edited,frame,out=[Path(tmp)/name for name in ("source.mp4","edited.mp4","frame.jpg","final.mp4")]
            run_checked("-v","error","-f","lavfi","-i","color=c=blue:s=180x320:r=24","-f","lavfi","-i","sine=frequency=440:sample_rate=48000","-t","3","-c:v","libx264","-threads","1","-pix_fmt","yuv420p","-c:a","aac",source)
            run_checked("-v","error","-f","lavfi","-i","color=c=red:s=180x320:r=24","-t","3","-c:v","libx264","-threads","1","-pix_fmt","yuv420p",edited)
            first_frame(source,frame)
            with Image.open(frame) as img:
                frame_ok=img.width<img.height
            final=preserve_sound(source,edited,out)
            return {"first_frame":frame_ok,"source_audio":final["audio"],"duration":abs(final["seconds"]-3)<.35,"portrait":final["width"]<final["height"],"source_digest":digest(source)!=digest(edited)}
    except Exception:
        return {"self_test":False}


@router.get("/character-status")
def character_status(request: Request):
    from app.providers.character import relay
    checks=_character_smoke()
    provider=request.app.state.providers.get("character_anchor")
    try:
        health=relay(request.app.state.config.bot_token,{"op":"health"})
    except Exception:
        health={}
    ready=bool(provider and provider.available and health.get("owner_ready")) and all(checks.values())
    return {"anchor":ready and health.get("image_ready") is True,"video":ready and health.get("runway_ready") is True,
            "owner_pilot":True,"checks":checks,"relay_connected":health.get("ok") is True}


@lru_cache(maxsize=1)
def _clip_smoke():
    from tempfile import TemporaryDirectory
    from app.providers.music_clip import assemble,audio_seconds,save
    from app.providers.video_continue import run_checked
    try:
        with TemporaryDirectory() as tmp:
            a,b,audio,out,manifest=[Path(tmp)/name for name in ("a.mp4","b.mp4","music.mp3","clip.mp4","manifest.json")]
            for path,color in ((a,"blue"),(b,"red")):
                run_checked("-v","error","-f","lavfi","-i",f"color=c={color}:s=180x320:r=24","-t","8","-c:v","libx264","-threads","1","-pix_fmt","yuv420p",path)
            run_checked("-v","error","-f","lavfi","-i","sine=frequency=440:sample_rate=48000","-t","20","-c:a","libmp3lame",audio)
            final=assemble([a,b],audio,2,(180,320),out)
            save(manifest,{"scenes":[{"state":"done","remote":"one"},{"state":"processing","remote":"two"}]})
            persisted=json.loads(manifest.read_text())
            from app.providers.music_clip import MusicClipProvider, digest
            from app.providers.base import ProviderRequest
            from app.providers.comet import CometVideoTaskPending, CometVideoSubmissionUnknown
            from shutil import copyfile
            from types import SimpleNamespace
            calls=[]
            def generate(**kw):
                remote=kw.get("provider_task_id")
                calls.append(remote)
                if len(calls)==1:
                    kw["on_update"]({"provider_task_id":"one","status":"completed"})
                    return {"video_url":"one"}
                if len(calls)==2:
                    kw["on_update"]({"provider_task_id":"two","status":"processing"})
                    raise CometVideoTaskPending("two","processing","test disconnect")
                if remote!="two":
                    raise RuntimeError("duplicate submission")
                return {"video_url":"two"}
            def downloader(url,path):
                copyfile(a if url=="one" else b,path)
            provider=MusicClipProvider(SimpleNamespace(client=SimpleNamespace(generate=generate)),"test",downloader,durable=False)
            payload={"_clip_inputs":{"audio":str(audio),"image":None,"hashes":[digest(audio)]},"_clip_output":str(Path(tmp)/"resume.mp4"),
                     "aspect":"9:16","start":2,"scenes":["first","second"]}
            try:
                provider.create(ProviderRequest("music_clip",payload,lambda progress:None))
                interrupted=False
            except CometVideoTaskPending:
                interrupted=True
            payload["provider_progress"]={"provider_task_id":"resume","status":"processing"}
            result=provider.create(ProviderRequest("music_clip",payload,lambda progress:None))
            no_duplicates=interrupted and calls==[None,None,"two"] and result.output.get("seconds")==16
            unknown_calls=[]
            def unknown(**kwargs):
                unknown_calls.append(True)
                raise CometVideoSubmissionUnknown()
            unknown_provider=MusicClipProvider(SimpleNamespace(client=SimpleNamespace(generate=unknown)),"test",downloader,durable=False)
            unknown_payload={**payload,"_clip_output":str(Path(tmp)/"unknown.mp4")}
            unknown_payload.pop("provider_progress")
            for _ in range(2):
                try:
                    unknown_provider.create(ProviderRequest("music_clip",unknown_payload,lambda progress:None))
                except CometVideoTaskPending:
                    pass
            unknown_safe=len(unknown_calls)==1
            return {"resume_without_duplicate":no_duplicates,"unknown_submission_blocked":unknown_safe,"audio_input":audio_seconds(audio)>=19.9,"two_scenes":abs(final["seconds"]-16)<.2,"audio_mux":final["audio"],"portrait":final["width"]==180 and final["height"]==320,"manifest":persisted["scenes"][1]["remote"]=="two"}
    except Exception:
        return {"self_test":False}


@router.get("/music-clip-status")
def music_clip_status(request: Request):
    from app.services.telegram_entitlements import call_bridge
    checks=_clip_smoke()
    provider=request.app.state.providers.get("music_clip")
    try:
        owner=call_bridge(request.app.state.config.bot_token,{"op":"health"}).get("owner_pilot_ready") is True
    except Exception:
        owner=False
    return {"ready":bool(provider and provider.available and owner) and all(checks.values()),"owner_pilot":True,"checks":checks,"seconds":16}


@lru_cache(maxsize=1)
def _storage_roundtrip():
    from app.services.durable_media import root, store, ensure_local, file_hash
    import hashlib
    sample=b"NEYRONIX media storage smoke test v1\n"*128
    path=root()/"generated"/"0"/"storage-smoke-v1.bin"
    try:
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_bytes(sample)
        store(path,0)
        path.unlink()
        restored=ensure_local(path,0)
        return {"write":True,"restore":restored,"sha256":restored and file_hash(path)==hashlib.sha256(sample).hexdigest(),
                "owner_isolation":not ensure_local(path,1)}
    except Exception:
        return {"self_test":False}
    finally:
        path.unlink(missing_ok=True)


@router.get("/storage-status")
def storage_status(request: Request, db: Database=Depends(get_database)):
    from app.services.durable_media import enabled, status
    try:
        info=status()
    except Exception:
        info={}
    from sqlalchemy import text
    sqlite=db.engine.dialect.name=="sqlite"
    mounted=False
    integrity=False
    if sqlite and db.engine.url.database and db.engine.url.database!=":memory:":
        target=Path(db.engine.url.database).resolve()
        disk=Path("/data")
        mounted=disk.is_mount() and target.is_relative_to(disk) and target.is_file()
        try:
            with db.engine.connect() as conn:
                integrity=conn.execute(text("PRAGMA quick_check")).scalar()=="ok"
        except Exception:
            pass
    return {"enabled":enabled(),"mounted":info.get("mounted") is True,
            "free_bytes":info.get("free_bytes"),"used_bytes":info.get("used_bytes"),"quota_bytes":info.get("quota_bytes"),
            "reserve_bytes":info.get("reserve_bytes"),"database_backend":db.engine.dialect.name,
            "database_persistence":("persistent_sqlite" if mounted else "local_sqlite") if sqlite else "external",
            "database_disk_mounted":mounted,"database_integrity":integrity,
            "checks":_storage_roundtrip() if enabled() and info.get("mounted") is True else {}}


@router.get("/research-status")
def research_status(request: Request):
    # Configuration/connection only; no provider call, no user information.
    from app.services.live_research import relay
    try:
        result=relay(request.app.state.config.bot_token,{"op":"health"})
        return {"connected":True,"configured":result.get("ready") is True,"owner_pilot":result.get("owner_pilot") is True}
    except Exception:
        return {"connected":False,"configured":False,"owner_pilot":False}
