"""Owner-only pilot of talking photos via the existing Telegram HeyGen key."""
import base64
import hmac
import io
import json
import os
import secrets
import tempfile
import time
import uuid
from pathlib import Path
from app.services.durable_media import ensure_local
from urllib.parse import urlsplit

import httpx
from PIL import Image, ImageOps
from sqlalchemy import select
from app.models import AccountIdentity, Asset
from app.providers.base import CostEstimate, ProviderCapabilities, ProviderResult
from app.providers.comet import CometVideoTaskPending
from app.providers.video_continue import probe, run_checked
from app.providers.video_translation import audio_duration
from app.providers.work_tools import AUDIO_TYPES, IMAGE_TYPES
from app.services.telegram_entitlements import bridge_mac, bridge_enabled, EntitlementUnavailable

URL="https://neyronix-bot-staging.onrender.com/internal/web-avatar"
VOICES={"alloy","nova","onyx"}


def enabled():
    return bridge_enabled() and os.getenv("WEB_AVATAR_RELAY_ENABLED","").strip().lower() in {"1","true","yes","on"}


def relay(token,payload,timeout=12):
    stamp=str(int(time.time()))
    nonce=secrets.token_hex(16)
    body=json.dumps(payload,separators=(",",":")).encode()
    try:
        r=httpx.post(URL,content=body,headers={"Content-Type":"application/json","X-Neyronix-Timestamp":stamp,
            "X-Neyronix-Nonce":nonce,"X-Neyronix-Signature":bridge_mac(token,"avatar-request",stamp,nonce,body)},
            timeout=timeout,follow_redirects=False,trust_env=False)
        if r.status_code==403:
            raise PermissionError("Тест аватаров доступен только подтверждённому владельцу")
        r.raise_for_status()
        if not hmac.compare_digest(r.headers.get("X-Neyronix-Signature",""),bridge_mac(token,"avatar-response",stamp,nonce,r.content)):
            raise ValueError("invalid signature")
        result=r.json()
        if not isinstance(result,dict) or result.get("ok") is not True:
            raise ValueError("invalid result")
        return result
    except (httpx.HTTPError,ValueError,TypeError) as exc:
        raise EntitlementUnavailable("Связь с HeyGen временно недоступна") from exc


def telegram_id(db,user_id):
    with db.session() as session:
        identity=session.scalar(select(AccountIdentity).where(AccountIdentity.user_id==user_id,AccountIdentity.provider=="telegram"))
        if identity is None or not identity.subject.isdigit():
            raise EntitlementUnavailable("Аккаунт Telegram не связан")
        return int(identity.subject)


def check_eligible(db,user_id,token):
    result=relay(token,{"op":"eligibility","telegram_user_id":telegram_id(db,user_id),"job_id":str(uuid.uuid4())})
    if result.get("eligible") is not True:
        raise PermissionError("Тест аватаров доступен только владельцу")


def resolve_avatar_input(db,user_id,payload):
    if set(payload)-{"asset_ids","prompt","operation","voice","consent","work_workflow"}:
        raise ValueError("Недопустимые параметры аватара")
    if payload.get("consent") is not True:
        raise ValueError("Подтвердите право использовать изображение и голос")
    ids=payload.get("asset_ids")
    operation=payload.get("operation")
    prompt=payload.get("prompt","")
    if not isinstance(prompt,str) or not isinstance(ids,list) or any(not isinstance(i,str) or len(i)>64 for i in ids):
        raise ValueError("Некорректные данные")
    if operation=="text":
        if len(ids)!=1 or not 1<=len(prompt.strip())<=300 or payload.get("voice") not in VOICES:
            raise ValueError("Загрузите фото и введите текст до 300 символов")
    elif operation=="audio":
        if len(ids)!=2 or prompt:
            raise ValueError("Загрузите фото и аудио")
    else:
        raise ValueError("Выберите способ озвучивания")
    root=Path(os.getenv("DATA_DIR","/tmp/neyronix-data")).resolve()/"assets"/str(user_id)
    sources=[]
    with db.session() as session:
        for index,asset_id in enumerate(ids):
            asset=session.get(Asset,asset_id)
            mimes=IMAGE_TYPES if index==0 else AUDIO_TYPES
            if asset is None or asset.user_id!=user_id or asset.mime_type not in mimes or not asset.uploaded_at or not asset.storage_path:
                raise ValueError("Файл не найден или недоступен")
            path=Path(asset.storage_path).resolve()
            if not path.is_relative_to(root) or not ensure_local(path,user_id) or not 0<path.stat().st_size<=10_000_000 or path.stat().st_size!=asset.size_bytes:
                raise ValueError("Некорректный файл (до 10 МБ)")
            sources.append({"path":str(path),"mime":asset.mime_type})
    try:
        with Image.open(sources[0]["path"]) as im:
            if not 1<=im.width*im.height<=32_000_000:
                raise ValueError("Изображение слишком большое")
            im.verify()
    except OSError as exc:
        raise ValueError("Некорректное изображение") from exc
    return sources


def prepare_image(path):
    with Image.open(path) as src:
        image=ImageOps.exif_transpose(src).convert("RGB")
        image.thumbnail((1600,1600))
        out=io.BytesIO()
        image.save(out,"JPEG",quality=88)
        return out.getvalue()


def prepare_audio(source,out):
    formats={"audio/webm":"matroska","video/webm":"matroska","audio/ogg":"ogg","audio/mpeg":"mp3","audio/mp4":"mov","audio/x-m4a":"mov","audio/wav":"wav","audio/x-wav":"wav","audio/aac":"aac"}
    fmt=formats.get(source["mime"])
    if not fmt:
        raise ValueError("Неподдерживаемый аудиоформат")
    run_checked("-v","error","-protocol_whitelist","file,pipe","-f",fmt,"-i",source["path"],"-vn","-t","16","-ac","1","-ar","24000","-c:a","libmp3lame","-b:a","128k",out)
    if not 2<=audio_duration(out)<=15.1:
        raise ValueError("Аудио должно длиться 2–15 секунд")


class AvatarProvider:
    def __init__(self,token,tts):
        self.token,self.tts=token,tts
        self.provider_name="heygen-avatar-iv-relay"
    @property
    def available(self):
        return bool(self.token and enabled())
    def capabilities(self):
        return ProviderCapabilities(frozenset({"talking_avatar"}),self.provider_name)
    def estimate_cost(self,request):
        return CostEstimate(0,self.provider_name)
    def create(self,request):
        p=request.payload
        sources=p["_avatar_sources"]
        output=Path(p["_avatar_output"])
        user=p["_avatar_telegram_user_id"]
        job=output.stem
        progress=p.get("provider_progress") or {}
        terms={"telegram_user_id":user,"job_id":job}
        output.parent.mkdir(parents=True,exist_ok=True)
        if output.is_file():
            meta=probe(output)
            return ProviderResult({"video_path":str(output),"model":"heygen-avatar-iv","seconds":meta["seconds"]})
        if not progress.get("provider_task_id"):
            with tempfile.TemporaryDirectory(prefix="neyronix-avatar-") as tmp:
                audio=Path(tmp)/"speech.mp3"
                if p["operation"]=="text":
                    if not self.tts:
                        raise ValueError("Голосовой провайдер не настроен")
                    from app.services.realtime_speech import speech_bytes
                    audio.write_bytes(speech_bytes(self.tts,model=os.getenv("OPENAI_TTS_MODEL","tts-1"),voice=p["voice"],text=p["prompt"],timeout=120))
                    if not 2<=audio_duration(audio)<=15.1:
                        raise ValueError("Речь должна длиться 2–15 секунд; измените текст")
                else:
                    prepare_audio(sources[1],audio)
                image=prepare_image(sources[0]["path"])
                if request.on_provider_update:
                    request.on_provider_update({"provider_task_id":job,"status":"submitting"})
                try:
                    result=relay(self.token,{"op":"submit",**terms,"image":base64.b64encode(image).decode(),"audio":base64.b64encode(audio.read_bytes()).decode()},timeout=240)
                except (EntitlementUnavailable,PermissionError) as exc:
                    raise CometVideoTaskPending(job,"submitting","Проверяем приём задачи; не запускайте повторно") from exc
                if result.get("state")=="failed":
                    raise ValueError("HeyGen отклонил задачу")
        deadline=time.monotonic()+240
        while time.monotonic()<deadline:
            try:
                result=relay(self.token,{"op":"status",**terms},timeout=45)
            except (EntitlementUnavailable,PermissionError) as exc:
                raise CometVideoTaskPending(job,"processing","Проверка статуса временно недоступна") from exc
            state=result.get("state")
            if request.on_provider_update:
                request.on_provider_update({"provider_task_id":job,"status":str(state or "processing")})
            if state=="failed":
                raise ValueError("HeyGen не завершил задачу")
            if state in {"unknown","missing"}:
                raise CometVideoTaskPending(job,"processing","Приём задачи не подтверждён; обратитесь в поддержку")
            if state=="completed":
                url=result.get("video_url","")
                parsed=urlsplit(url)
                hosts={"files.heygen.ai","resource.heygen.ai","resource2.heygen.ai"}|{h.strip().lower() for h in os.getenv("WEB_HEYGEN_MEDIA_HOSTS","").split(",") if h.strip()}
                if parsed.scheme!="https" or parsed.hostname not in hosts or parsed.username or parsed.password or parsed.port not in (443,None):
                    raise CometVideoTaskPending(job,"completed","Адрес готового файла требует проверки")
                part=output.with_suffix(".partial.mp4")
                try:
                    with httpx.stream("GET",url,timeout=120,follow_redirects=False,trust_env=False) as response:
                        response.raise_for_status()
                        size=0
                        with part.open("wb") as file:
                            for chunk in response.iter_bytes():
                                size+=len(chunk)
                                if size>50_000_000:
                                    raise ValueError("MP4 слишком большой")
                                file.write(chunk)
                    meta=probe(part)
                    if not meta["audio"] or not 1.8<=meta["seconds"]<=17:
                        raise ValueError("Не удалось проверить результат аватара")
                    os.replace(part,output)
                    return ProviderResult({"video_path":str(output),"model":"heygen-avatar-iv","seconds":meta["seconds"]})
                except (httpx.HTTPError,OSError,ValueError) as exc:
                    raise CometVideoTaskPending(job,"completed","Не удалось получить проверенный MP4") from exc
                finally:
                    part.unlink(missing_ok=True)
            time.sleep(8)
        raise CometVideoTaskPending(job,"processing","HeyGen ещё обрабатывает видео")
