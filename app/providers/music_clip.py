"""Two-scene musical clip pilot: approved soundtrack, storyboard, resumable renders."""
import fcntl
import hashlib
import json
import os
import re
import time
from pathlib import Path
from app.services.durable_media import ensure_local, store, enabled as durable_enabled, StorageUnavailable
from PIL import Image
from app.models import Asset, TaskState
from app.services.tasks import TaskService
from app.services.telegram_entitlements import bridge_enabled
from app.services.provider_media import download_provider_video
from app.providers.base import CostEstimate, ProviderCapabilities, ProviderResult
from app.providers.comet import CometVideoTaskPending, CometVideoSubmissionUnknown
from app.providers.video_continue import probe, run_checked, extract_frame, ffmpeg
from app.providers.avatar import prepare_image

MODEL="seedance-2-5"
SCENE_SECONDS=8
TOTAL=16
KIND="music_clip"
SIZES={"9:16":(720,1280),"16:9":(1280,720),"1:1":(720,720)}

def digest(path):
    h=hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda:f.read(1024*1024),b""):
            h.update(chunk)
    return h.hexdigest()

def audio_seconds(path):
    report=ffmpeg("-protocol_whitelist","file,pipe","-f","mp3","-i",path,timeout=20).stderr.decode("utf-8","replace")
    found=re.search(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)",report)
    if not found or "Audio:" not in report:
        raise ValueError("Нужен корректный MP3")
    return int(found[1])*3600+int(found[2])*60+float(found[3])

def resolve_clip(db,user_id,p):
    if set(p)-{"asset_ids","music_task_id","track_index","audio_asset_id","start","aspect","scenes","approved","consent","work_workflow"}:
        raise ValueError("Недопустимые параметры клипа")
    if p.get("approved") is not True or p.get("consent") is not True:
        raise ValueError("Утвердите музыку и сцены и подтвердите права")
    scenes=p.get("scenes")
    if not isinstance(scenes,list) or len(scenes)!=2 or any(not isinstance(s,str) or not 1<=len(s.strip())<=700 for s in scenes):
        raise ValueError("Опишите две сцены (до 700 символов каждая)")
    if not isinstance(p.get("aspect"),str) or p["aspect"] not in SIZES or type(p.get("start")) is not int or not 0<=p["start"]<=600:
        raise ValueError("Некорректный формат или начало фрагмента")
    root=Path(os.getenv("DATA_DIR","/tmp/neyronix-data")).resolve()
    def asset(ident,mimes,limit):
        if not isinstance(ident,str) or not 1<=len(ident)<=64:
            raise ValueError("Файл не выбран")
        with db.session() as session:
            a=session.get(Asset,ident)
            if a is None or a.user_id!=user_id or a.mime_type not in mimes or not a.uploaded_at or not a.storage_path:
                raise ValueError("Файл не найден")
            path=Path(a.storage_path).resolve()
            if not path.is_relative_to(root/"assets"/str(user_id)) or not ensure_local(path,user_id) or not 0<path.stat().st_size<=limit or path.stat().st_size!=a.size_bytes:
                raise ValueError("Файл недоступен или превышает лимит")
            return path
    if bool(p.get("music_task_id"))==bool(p.get("audio_asset_id")):
        raise ValueError("Выберите один трек Suno или загрузите MP3")
    if p.get("music_task_id"):
        if not isinstance(p["music_task_id"],str) or type(p.get("track_index")) is not int:
            raise ValueError("Некорректный трек")
        try: task=TaskService(db).get_task(p["music_task_id"],user_id)
        except KeyError as exc: raise ValueError("Трек не найден") from exc
        tracks=(task.result or {}).get("tracks",[]) if isinstance(task.result,dict) else []
        index=p["track_index"]
        if task.kind!="audio" or task.state is not TaskState.COMPLETED or not 0<=index<len(tracks):
            raise ValueError("Сначала завершите генерацию музыки")
        audio=Path(str(tracks[index].get("path") or "")).resolve()
        if not audio.is_relative_to(root/"generated"/str(user_id)/"audio") or not ensure_local(audio,user_id) or not 0<audio.stat().st_size<=60_000_000:
            raise ValueError("Трек больше недоступен")
    else:
        audio=asset(p["audio_asset_id"],{"audio/mpeg"},20_000_000)
    if audio_seconds(audio)<p["start"]+TOTAL-.05:
        raise ValueError("В выбранном фрагменте должно быть не менее 16 секунд музыки")
    ids=p.get("asset_ids",[])
    if not isinstance(ids,list) or len(ids)>1:
        raise ValueError("Можно загрузить одно стартовое фото")
    image=asset(ids[0],{"image/jpeg","image/png","image/webp"},10_000_000) if ids else None
    if image:
        try:
            with Image.open(image) as im:
                if im.width*im.height>16_000_000: raise ValueError("Фото слишком большое")
                im.verify()
        except OSError as exc: raise ValueError("Некорректное фото") from exc
    return {"audio":str(audio),"image":str(image) if image else None,"hashes":[digest(audio)]+([digest(image)] if image else [])}

def assemble(scenes,audio,start,size,out):
    w,h=size
    args=["-v","error"]
    filters=[]
    for i,scene in enumerate(scenes):
        meta=probe(scene)
        if abs(meta["seconds"]-SCENE_SECONDS)>.5:
            raise ValueError("Длительность сцены отличается от утверждённой")
        args+=["-protocol_whitelist","file,pipe","-f","mov","-i",scene]
        filters.append(f"[{i}:v:0]setpts=PTS-STARTPTS,fps=24,scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,format=yuv420p,tpad=stop_mode=clone:stop_duration=0.5,trim=duration=8[v{i}]")
    args+=["-protocol_whitelist","file,pipe","-f","mp3","-ss",str(start),"-i",audio]
    filters.append("[v0][v1]concat=n=2:v=1:a=0[v]")
    filters.append("[2:a:0]asetpts=PTS-STARTPTS,atrim=duration=16,afade=t=out:st=15.8:d=0.2[a]")
    args+=["-filter_complex_threads","1","-filter_complex",";".join(filters),"-map","[v]","-map","[a]","-c:v","libx264","-threads","1","-preset","veryfast","-crf","23","-c:a","aac","-b:a","192k","-t","16","-movflags","+faststart",out]
    run_checked(*args,timeout=180)
    final=probe(out)
    if abs(final["seconds"]-TOTAL)>.2 or not final["audio"] or (final["width"],final["height"])!=size:
        raise ValueError("Не удалось проверить итоговый клип")
    return final

def save(path,data):
    temp=path.with_suffix(".tmp")
    with temp.open("w",encoding="utf-8") as f:
        json.dump(data,f,ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(temp,path)

class MusicClipProvider:
    def __init__(self,video,token,downloader=download_provider_video,*,durable=True):
        self.video,self.token,self.downloader,self.durable=video,token,downloader,durable
        self.provider_name="neyronix-music-clip-owner-pilot"
    @property
    def available(self):
        return bool(self.token and bridge_enabled() and os.getenv("WEB_MUSIC_CLIP_PILOT_ENABLED","").lower() in {"1","true","yes","on"} and self.video.available and MODEL in self.video.model_allowlist)
    def capabilities(self):
        return ProviderCapabilities(frozenset({KIND}),self.provider_name)
    def estimate_cost(self,request):
        return CostEstimate(0,self.provider_name)
    def create(self,request):
        p=request.payload
        inputs=p["_clip_inputs"]
        out=Path(p["_clip_output"])
        job=out.stem
        folder=out.parent/(job+"-scenes")
        folder.mkdir(parents=True,exist_ok=True)
        with (folder/"lock").open("a") as lock:
            try: fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError as exc: raise CometVideoTaskPending(job,"processing","Клип уже обрабатывается") from exc
            return self._render(request,inputs,out,folder,job)
    def _render(self,request,inputs,out,folder,job):
        p=request.payload
        manifest=folder/"manifest.json"
        def pending(state,reason):
            return CometVideoTaskPending(job,state,reason)
        durable=self.durable and durable_enabled()
        checkpoint=(p.get("provider_progress") or {}).get("checkpoint")
        def notify(state):
            if request.on_provider_update:
                request.on_provider_update({"provider_task_id":job,"status":state,**({"checkpoint":checkpoint} if checkpoint else {})})
        def persist(data,state):
            nonlocal checkpoint
            save(manifest,data)
            if durable:
                checkpoint=digest(manifest)
                target=folder/f"checkpoint-{checkpoint}.json"
                try:
                    store(manifest,destination=target)
                except (StorageUnavailable,OSError,ValueError) as exc:
                    raise pending("processing","Хранилище контрольной точки недоступно; новая отправка заблокирована") from exc
            notify(state)
        if durable and not manifest.is_file() and checkpoint:
            if not isinstance(checkpoint,str) or not re.fullmatch(r"[a-f0-9]{64}",checkpoint):
                raise pending("processing","Некорректная контрольная точка")
            target=folder/f"checkpoint-{checkpoint}.json"
            if not ensure_local(target) or digest(target)!=checkpoint:
                raise pending("processing","Контрольная точка недоступна; повторный запуск заблокирован")
            save(manifest,json.loads(target.read_text()))
        if out.is_file():
            final=probe(out)
            if abs(final["seconds"]-TOTAL)<=.2 and final["audio"]:
                return ProviderResult({"video_path":str(out),"model":MODEL,"seconds":final["seconds"]})
        if manifest.is_file():
            try: data=json.loads(manifest.read_text())
            except (OSError,ValueError) as exc: raise pending("processing","Манифест недоступен; новый запуск заблокирован") from exc
            if data.get("hashes")!=inputs["hashes"] or len(data.get("scenes",[]))!=2:
                raise pending("processing","Исходные файлы или манифест изменились")
        elif p.get("provider_progress"):
            raise pending("processing","Манифест потерян; повторный запуск заблокирован")
        else:
            data={"hashes":inputs["hashes"],"scenes":[{"state":"new"},{"state":"new"}]}
            persist(data,"preparing")
        w,h=SIZES[p["aspect"]]
        paths=[]
        for i,scene in enumerate(data["scenes"]):
            local=folder/f"scene-{i}.mp4"
            paths.append(local)
            if scene["state"]=="done":
                if not (ensure_local(local) if durable else local.is_file()) or digest(local)!=scene.get("sha"):
                    raise pending("processing","Сохранённая сцена потеряна")
                continue
            remote=scene.get("remote")
            if scene["state"]=="submitting" and not remote:
                raise pending("processing","Не подтверждён приём сцены; обратитесь в поддержку")
            if scene["state"]=="failed":
                raise ValueError("Провайдер отклонил сцену")
            ref=None
            if not remote:
                if i:
                    ref=folder/"previous.jpg"
                    extract_frame(paths[0],ref,probe(paths[0]))
                elif inputs["image"]:
                    ref=folder/"reference.jpg"
                    ref.write_bytes(prepare_image(inputs["image"]))
                scene["state"]="submitting"
                persist(data,"submitting")
            def update(progress):
                ident=str(progress.get("provider_task_id") or "")
                if ident:
                    scene["remote"]=ident
                    scene["state"]="failed" if str(progress.get("status","")).lower() in {"failed","error","cancelled","canceled"} else "processing"
                    persist(data,"processing")
                else:
                    notify("processing")
            try:
                result=self.video.client.generate(model=MODEL,prompt=("Cinematic music video, no spoken dialogue or singing to camera. Preserve continuity with reference. "+p["scenes"][i]),
                    input_reference_path=str(ref) if ref else None,mime_type="image/jpeg",seconds=8,size=f"{w}x{h}",
                    provider_task_id=remote or None,on_update=update)
            except CometVideoTaskPending as exc:
                scene["remote"]=exc.provider_task_id
                scene["state"]="processing"
                persist(data,"processing")
                raise pending("processing","Ожидаем сцену "+str(i+1)) from exc
            except CometVideoSubmissionUnknown as exc:
                raise pending("processing","Приём сцены не подтверждён; не запускайте повторно") from exc
            except Exception as exc:
                if scene.get("state")=="failed":
                    raise ValueError("Провайдер подтвердил ошибку сцены "+str(i+1)) from exc
                # A known provider ID may still yield a result. Never submit again automatically.
                raise pending("processing","Не удалось проверить сцену "+str(i+1)) from exc
            try:
                notify("downloading")
                part=local.with_suffix(".partial.mp4")
                self.downloader(result["video_url"],part)
                if abs(probe(part)["seconds"]-8)>.5:
                    raise ValueError("Некорректная длительность сцены")
                os.replace(part,local)
                if durable:
                    store(local)
                scene.update(state="done",sha=digest(local))
                persist(data,"scene_saved")
            except (OSError,ValueError,KeyError,TypeError,StorageUnavailable) as exc:
                raise pending("completed","Сцена создана; повторяем получение MP4") from exc
        notify("assembling")
        part=out.with_suffix(".partial.mp4")
        try:
            if digest(inputs["audio"])!=inputs["hashes"][0]:
                raise ValueError("Музыка изменилась")
            final=assemble(paths,inputs["audio"],p["start"],(w,h),part)
            os.replace(part,out)
        except Exception as exc:
            raise pending("completed","Сцены готовы; повторяем сборку MP4") from exc
        finally:
            part.unlink(missing_ok=True)
        return ProviderResult({"video_path":str(out),"model":MODEL,"seconds":final["seconds"],"size":f"{w}x{h}"})
