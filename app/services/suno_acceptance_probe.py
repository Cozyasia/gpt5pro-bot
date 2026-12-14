"""Real or mocked Suno acceptance on isolated wallet and storage."""
import os,json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.api.routes import generations,music
from app.db import Database
from app.models import User
from app.services.auth import issue_access_token
from app.services.credits import CreditService
from app.workers.tasks import run_generation_task
from app.providers.music_clip import audio_seconds

def check(ok,label):
    if not ok: raise AssertionError(label)

def exercise(provider,root,*,stages=("vocal_song","instrumental"),resume=None):
    db=Database("sqlite:///"+str(Path(root)/"music-test.sqlite"))
    try:
        db.create_all()
        with db.session() as s:s.add_all([User(id=1),User(id=2)])
        wallet=CreditService(db)
        wallet.add_credits(1,200,"synthetic-only")
        app=FastAPI()
        app.state.db=db
        app.state.config=SimpleNamespace(bot_token="synthetic",data_dir=root)
        app.state.token_secret="isolated-music-acceptance-secret"
        app.state.providers={"audio":provider}
        app.state.run_tasks=False
        for router in (generations.router,music.router):app.include_router(router)
        headers={"Authorization":"Bearer "+issue_access_token(1,app.state.token_secret)[0]}
        other={"Authorization":"Bearer "+issue_access_token(2,app.state.token_secret)[0]}
        with TestClient(app) as http:
            for preset in stages:
                payload={"model_id":"suno-music","preset":preset,"prompt":"Original upbeat acoustic folk, 30 seconds. Russian vocals." if preset=="vocal_song" else "Original mellow acoustic guitar and piano, instrumental only, no voices.","lyrics":"Солнце светит над рекой,\nНовый день зовёт домой.\nВетер тихо шелестит,\nНаша песенка звучит." if preset=="vocal_song" else "","instrumental":preset=="instrumental"}
                def estimate(p):
                    return http.post("/api/v1/generations/estimate",headers=headers,json={"kind":"audio","payload":p})
                check(estimate({**payload,"provider_progress":{"provider_task_id":"foreign"}}).status_code==422,"injection")
                q=estimate(payload)
                check(q.status_code==200,"estimate")
                q=q.json()
                check(q["credits"]==60,"quote")
                params={"kind":"audio","payload":payload,"estimated_credits":60,"estimate_token":q["estimate_token"],"idempotency_key":"music-"+preset}
                r=http.post("/api/v1/generations/confirm",headers=headers,json=params)
                check(r.status_code==202,"confirm")
                tid=r.json()["id"]
                check(http.post("/api/v1/generations/confirm",headers=headers,json=params).json()["id"]==tid,"repeat confirm")
                if resume and preset in resume:
                    # Only this isolated operator harness can insert the known prior test job.
                    from app.models import GenerationTask
                    with db.session() as s:
                        task=s.get(GenerationTask,tid)
                        task.payload={**task.payload,"provider_progress":{"provider_task_id":resume[preset],"status":"completed"}}
                run_generation_task(tid,db,{"audio":provider})
                run_generation_task(tid,db,{"audio":provider})
                task=http.get("/api/v1/tasks/"+tid,headers=headers).json()
                check(task["state"]=="completed","completed "+preset)
                tracks=task["result"]["tracks"]
                check(1<=len(tracks)<=4,"tracks")
                durations=[]
                for t in tracks:
                    url=t["url"]
                    check(http.get(url,headers=other).status_code==404,"ownership")
                    f=http.get(url,headers=headers)
                    check(f.status_code==200 and f.headers["content-type"]=="audio/mpeg","playback")
                    p=Path(root)/"verified.mp3";p.write_bytes(f.content)
                    durations.append(round(audio_seconds(p),2))
                    check(durations[-1]>0,"duration")
                    link=http.post(url+"/download-link",headers=headers)
                    check(link.status_code==200,"download link")
                    d=http.get(link.json()["url"])
                    check(d.status_code==200 and d.content==f.content,"download bytes")
                    check(http.get(link.json()["url"]+"bad").status_code==403,"bad signature")
                print("WEB_SUNO_ACCEPTANCE "+json.dumps({"stage":preset,"success":True,"model":provider.client.model,"tracks":len(tracks),"durations":durations,"quote":60,"download":True,"customer_wallet_writes":False},separators=(",",":")),flush=True)
            check(wallet.balance(1)==200-60*len(stages),"exact debit")
            check(len(http.get("/api/v1/tasks",headers=headers).json())==len(stages),"history")
        return {"success":True,"stages":len(stages),"customer_wallet_writes":False}
    finally:db.dispose()

def main():
    from app.config import RuntimeConfig
    from app.providers.suno import suno_provider_from_env
    cfg=RuntimeConfig.from_env()
    with TemporaryDirectory(prefix="suno-probe-") as tmp:
        os.environ.update({"DATA_DIR":tmp,"WEB_DURABLE_MEDIA_ENABLED":"0","WEB_TELEGRAM_ENTITLEMENTS_ENABLED":"0","WEB_SHARED_WALLET_OWNER_PILOT":"0","WEB_SHARED_WALLET_WRITE_ENABLED":"0"})
        provider=suno_provider_from_env(cfg.comet_api_key,cfg.comet_base_url,300,tmp)
        if provider.client.model!="chirp-bluejay" or provider.client.base_url!="https://api.cometapi.com":raise ValueError("Exact model required")
        provider.client.timeout_s=300
        previous=os.getenv("WEB_SUNO_RECOVERY_JOB","").strip()
        if previous:
            import uuid
            if str(uuid.UUID(previous))!=previous: raise ValueError("Invalid recovery job")
        print("WEB_SUNO_ACCEPTANCE_SUMMARY "+json.dumps(exercise(provider,tmp,resume={"vocal_song":previous} if previous else None),separators=(",",":")),flush=True)

if __name__=="__main__":
    try:main()
    except Exception as exc:print("WEB_SUNO_ACCEPTANCE_SUMMARY "+json.dumps({"success":False,"error_type":type(exc).__name__,"check":str(exc) if isinstance(exc,AssertionError) else None}),flush=True)
