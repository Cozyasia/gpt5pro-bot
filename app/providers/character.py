"""Two-stage owner-only Character Pack workflow. Approval binds the exact source and keyframe."""
import base64
import hashlib
import hmac
import json
import os
import secrets
import tempfile
import time
from pathlib import Path
from app.services.durable_media import ensure_local

import httpx
from PIL import Image
from app.models import Asset, TaskState
from app.services.tasks import TaskService
from app.services.telegram_entitlements import bridge_mac, bridge_enabled, EntitlementUnavailable
from app.services.provider_media import download_provider_video
from app.providers.avatar import telegram_id, prepare_image
from app.providers.base import CostEstimate, ProviderCapabilities, ProviderResult
from app.providers.comet import CometVideoTaskPending
from app.providers.video_continue import probe, run_checked

URL="https://neyronix-bot-staging.onrender.com/internal/web-character"
KINDS={"character_anchor","character_video"}


def relay(token,payload,timeout=12):
    stamp=str(int(time.time()))
    nonce=secrets.token_hex(16)
    body=json.dumps(payload,separators=(",",":")).encode()
    try:
        r=httpx.post(URL,content=body,headers={"Content-Type":"application/json","X-Neyronix-Timestamp":stamp,
            "X-Neyronix-Nonce":nonce,"X-Neyronix-Signature":bridge_mac(token,"character-request",stamp,nonce,body)},
            timeout=timeout,follow_redirects=False,trust_env=False)
        if r.status_code==403:
            raise PermissionError("Тест замены персонажа доступен только владельцу")
        r.raise_for_status()
        if not hmac.compare_digest(r.headers.get("X-Neyronix-Signature",""),bridge_mac(token,"character-response",stamp,nonce,r.content)):
            raise ValueError("invalid signature")
        data=r.json()
        if not isinstance(data,dict) or data.get("ok") is not True:
            raise ValueError("invalid response")
        return data
    except (httpx.HTTPError,ValueError,TypeError) as exc:
        raise EntitlementUnavailable("Связь с Character Pack временно недоступна") from exc


def enabled():
    return bridge_enabled() and os.getenv("WEB_CHARACTER_PILOT_ENABLED","").lower() in {"1","true","yes","on"}


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def source_meta(path):
    meta=probe(path)
    if not 3<=meta["seconds"]<=10:
        raise ValueError("Исходный MP4 должен длиться 3–10 секунд")
    return meta


def assets(db,user_id,ids):
    if not isinstance(ids,list) or len(ids)!=4 or any(not isinstance(i,str) or len(i)>64 for i in ids) or len(set(ids))!=4:
        raise ValueError("Нужны MP4 и три отдельные фотографии")
    root=Path(os.getenv("DATA_DIR","/tmp/neyronix-data")).resolve()/"assets"/str(user_id)
    paths=[]
    with db.session() as session:
        for index,ident in enumerate(ids):
            asset=session.get(Asset,ident)
            mimes={"video/mp4"} if index==0 else {"image/jpeg","image/png","image/webp"}
            limit=12_000_000 if index==0 else 10_000_000
            if asset is None or asset.user_id!=user_id or asset.mime_type not in mimes or not asset.uploaded_at or not asset.storage_path:
                raise ValueError("Файл не найден или недоступен")
            path=Path(asset.storage_path).resolve()
            if not path.is_relative_to(root) or not ensure_local(path,user_id) or not 0<path.stat().st_size<=limit or path.stat().st_size!=asset.size_bytes:
                raise ValueError("Некорректный файл или размер")
            paths.append(str(path))
    source_meta(paths[0])
    for path in paths[1:]:
        try:
            with Image.open(path) as image:
                if image.width*image.height>16_000_000:
                    raise ValueError("Слишком большое изображение")
                image.verify()
        except OSError as exc:
            raise ValueError("Некорректная фотография") from exc
    return paths


def anchor_file(db,user_id,task_id):
    try:
        task=TaskService(db).get_task(task_id,user_id)
    except KeyError as exc:
        raise ValueError("Контрольный кадр не найден") from exc
    if task.kind!="character_anchor" or task.state is not TaskState.COMPLETED:
        raise ValueError("Контрольный кадр ещё не готов")
    result=task.result if isinstance(task.result,dict) else {}
    path=Path(str(result.get("image_path") or "")).resolve()
    root=Path(os.getenv("DATA_DIR","/tmp/neyronix-data")).resolve()/"generated"/str(user_id)
    if not path.is_relative_to(root) or not ensure_local(path,user_id) or path.suffix!=".jpg" or digest(path)!=result.get("anchor_sha"):
        raise ValueError("Контрольный кадр недоступен")
    return task,path


def resolve_character(db,user_id,kind,payload):
    if kind=="character_anchor":
        if set(payload)-{"asset_ids","prompt","consent","no_visible_speech","work_workflow"}:
            raise ValueError("Недопустимые параметры")
        brief=payload.get("prompt","")
        if not isinstance(brief,str) or len(brief)>700 or payload.get("consent") is not True or payload.get("no_visible_speech") is not True:
            raise ValueError("Подтвердите права и отсутствие видимой речи/вокала")
        paths=assets(db,user_id,payload.get("asset_ids"))
        return {"paths":paths,"brief":brief,"source_sha":digest(paths[0]),"input_hashes":[digest(path) for path in paths]}
    if set(payload)-{"anchor_id","approved","work_workflow"} or payload.get("approved") is not True or not isinstance(payload.get("anchor_id"),str):
        raise ValueError("Сначала утвердите контрольный кадр")
    task,path=anchor_file(db,user_id,payload["anchor_id"])
    paths=assets(db,user_id,task.payload.get("asset_ids"))
    if digest(paths[0])!=task.result.get("source_sha"):
        raise ValueError("Исходное видео изменилось. Создайте новый кадр.")
    return {"paths":paths,"brief":task.payload.get("prompt",""),"anchor_id":task.id,"source_sha":task.result["source_sha"],"input_hashes":[digest(paths[0]),digest(path)]}


def first_frame(source,out):
    run_checked("-v","error","-protocol_whitelist","file,pipe","-f","mov","-i",source,"-map","0:v:0","-frames:v","1",
        "-vf","scale=1280:1280:force_original_aspect_ratio=decrease","-q:v","2",out)
    if not out.is_file() or out.stat().st_size<100:
        raise ValueError("Не удалось получить первый кадр")


def preserve_sound(source,edited,out):
    a,b=source_meta(source),probe(edited)
    if abs(a["seconds"]-b["seconds"])>.45:
        raise ValueError("Длительность результата не соответствует оригиналу")
    if abs(a["width"]/a["height"]-b["width"]/b["height"])>.12:
        raise ValueError("Пропорции результата не соответствуют оригиналу")
    args=["-v","error","-protocol_whitelist","file,pipe","-f","mov","-i",edited,
        "-protocol_whitelist","file,pipe","-f","mov","-i",source,"-map","0:v:0"]
    if a["audio"]:
        args+=["-map","1:a:0","-c:a","aac","-b:a","160k"]
    else:
        args+=["-an"]
    args+=["-c:v","libx264","-threads","1","-preset","veryfast","-pix_fmt","yuv420p","-t",str(a["seconds"]),"-movflags","+faststart",out]
    run_checked(*args)
    final=probe(out)
    if abs(final["seconds"]-a["seconds"])>.45 or final["audio"]!=a["audio"]:
        raise ValueError("Не удалось проверить сборку исходной аудиодорожки")
    return final


class CharacterProvider:
    def __init__(self,token,kind):
        self.token,self.kind=token,kind
        self.provider_name="neyronix-character-owner-pilot"
    @property
    def available(self):
        return bool(self.token and enabled())
    def capabilities(self):
        return ProviderCapabilities(frozenset({self.kind}),self.provider_name)
    def estimate_cost(self,request):
        status=relay(self.token,{"op":"health"})
        if not status.get("owner_ready") or not status.get("image_ready" if self.kind=="character_anchor" else "runway_ready"):
            raise EntitlementUnavailable("Провайдер этого этапа не настроен")
        return CostEstimate(0,self.provider_name)
    def create(self,request):
        p=request.payload
        inputs=p["_character_inputs"]
        source=Path(inputs["paths"][0])
        output=Path(p["_character_output"])
        job=output.stem
        terms={"telegram_user_id":p["_character_telegram_id"],"job_id":job}
        anchor=self.kind=="character_anchor"
        output.parent.mkdir(parents=True,exist_ok=True)
        if output.is_file():
            if anchor:
                return ProviderResult({"image_path":str(output),"anchor_sha":digest(output),"source_sha":inputs["source_sha"]})
            return ProviderResult({"video_path":str(output),"model":"runway-aleph","seconds":probe(output)["seconds"]})
        if not p.get("provider_progress"):
            if digest(source)!=inputs["source_sha"]:
                raise ValueError("Исходник изменился")
            if anchor:
                with tempfile.TemporaryDirectory() as tmp:
                    frame=Path(tmp)/"frame.jpg"
                    first_frame(source,frame)
                    images=[prepare_image(frame)]+[prepare_image(path) for path in inputs["paths"][1:]]
                body={"op":"anchor",**terms,"brief":inputs["brief"],"images":[base64.b64encode(i).decode() for i in images]}
            else:
                body={"op":"video",**terms,"brief":inputs["brief"],"anchor_id":inputs["anchor_id"],"video":base64.b64encode(source.read_bytes()).decode()}
            if request.on_provider_update:
                request.on_provider_update({"provider_task_id":job,"status":"submitting"})
            try:
                reply=relay(self.token,body,timeout=240)
            except (EntitlementUnavailable,PermissionError) as exc:
                raise CometVideoTaskPending(job,"submitting","Проверяем приём задачи; не запускайте повторно") from exc
        else:
            reply={}
        deadline=time.monotonic()+240
        while time.monotonic()<deadline:
            if not reply:
                try:
                    reply=relay(self.token,{"op":"anchor_status" if anchor else "video_status",**terms},timeout=45)
                except (EntitlementUnavailable,PermissionError) as exc:
                    raise CometVideoTaskPending(job,"processing","Проверка результата временно недоступна") from exc
            state=reply.get("state")
            if request.on_provider_update:
                request.on_provider_update({"provider_task_id":job,"status":str(state or "processing")})
            if state=="failed":
                raise ValueError("Провайдер отклонил задачу")
            if state in {"unknown","missing"}:
                raise CometVideoTaskPending(job,"processing","Приём задачи не подтверждён; обратитесь в поддержку")
            if state=="completed":
                part=output.with_suffix(".partial"+output.suffix)
                try:
                    if anchor:
                        raw=base64.b64decode(reply["image"],validate=True)
                        if not 100<=len(raw)<=3_000_000:
                            raise ValueError("Некорректный кадр")
                        part.write_bytes(raw)
                        with Image.open(part) as img:
                            img.verify()
                        if digest(source)!=inputs["source_sha"]:
                            raise ValueError("Исходник изменился")
                        os.replace(part,output)
                        return ProviderResult({"image_path":str(output),"anchor_sha":digest(output),"source_sha":inputs["source_sha"]})
                    with tempfile.TemporaryDirectory() as tmp:
                        video=Path(tmp)/"provider.mp4"
                        download_provider_video(reply["video_url"],video)
                        if digest(source)!=inputs["source_sha"]:
                            raise ValueError("Исходник изменился")
                        meta=preserve_sound(source,video,part)
                    os.replace(part,output)
                    return ProviderResult({"video_path":str(output),"model":"runway-aleph","seconds":meta["seconds"]})
                except (OSError,ValueError,KeyError) as exc:
                    raise CometVideoTaskPending(job,"completed","Результат получен, проверяем и сохраняем файл") from exc
                finally:
                    part.unlink(missing_ok=True)
            reply={}
            time.sleep(8)
        raise CometVideoTaskPending(job,"processing","Провайдер ещё обрабатывает запрос")
