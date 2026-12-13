"""Native photo-studio acceptance harness, using isolated database and files."""
import os
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from PIL import Image
from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.api.routes import generations,projects
from app.db import Database
from app.models import User
from app.services.auth import issue_access_token
from app.services.credits import CreditService
from app.workers.tasks import run_generation_task

def check(condition,label):
    if not condition:
        raise AssertionError(label)

def exercise(provider,root,*,preview=False):
    db=Database("sqlite:///"+str(Path(root)/"photo-test.sqlite"))
    try:
        db.create_all()
        with db.session() as s:
            s.add_all([User(id=1),User(id=2)])
        wallet=CreditService(db)
        wallet.add_credits(1,100,"synthetic-only")
        app=FastAPI()
        app.state.db=db
        app.state.config=SimpleNamespace(bot_token="synthetic",data_dir=root)
        app.state.token_secret="isolated-photo-acceptance-test-secret"
        app.state.providers={"image":provider}
        app.state.run_tasks=False
        for router in (projects.router,generations.router):
            app.include_router(router)
        headers={"Authorization":"Bearer "+issue_access_token(1,app.state.token_secret)[0]}
        other={"Authorization":"Bearer "+issue_access_token(2,app.state.token_secret)[0]}
        with TestClient(app) as http:
            def upload(raw):
                r=http.post("/api/v1/projects",headers=headers,json={"name":"Synthetic photo studio"})
                check(r.status_code==201,"project")
                pid=r.json()["id"]
                r=http.post(f"/api/v1/projects/{pid}/assets",headers=headers,json={"filename":"bottle.png","mime_type":"image/png","size_bytes":len(raw)})
                check(r.status_code==201,"asset")
                a=r.json()
                r=http.post(a["upload_url"],headers=headers,files={"file":("bottle.png",raw,"image/png")})
                check(r.status_code==200,"upload")
                return a["id"]
            def stage(name,payload,price):
                r=http.post("/api/v1/generations/estimate",headers=headers,json={"kind":"image","payload":payload})
                check(r.status_code==200,"estimate "+name)
                q=r.json()
                check(q["credits"]==price,"quote "+name)
                params={"kind":"image","payload":payload,"estimated_credits":price,"estimate_token":q["estimate_token"],"idempotency_key":"photo-test-"+name}
                r=http.post("/api/v1/generations/confirm",headers=headers,json=params)
                check(r.status_code==202,"confirm "+name)
                tid=r.json()["id"]
                r=http.post("/api/v1/generations/confirm",headers=headers,json=params)
                check(r.status_code==202 and r.json()["id"]==tid,"idempotent confirm")
                run_generation_task(tid,db,{"image":provider})
                run_generation_task(tid,db,{"image":provider})
                result=http.get("/api/v1/tasks/"+tid,headers=headers).json()
                check(result["state"]=="completed","completed "+name)
                check(result["result"]["image_url"]=="/api/v1/tasks/"+tid+"/image","protected history")
                check("image_path" not in result["result"],"private path")
                url=result["result"]["image_url"]
                check(http.get(url,headers=other).status_code==404,"ownership")
                file=http.get(url,headers=headers)
                check(file.status_code==200 and file.headers["content-type"]=="image/png","download")
                link=http.post(url+"/download-link",headers=headers)
                check(link.status_code==200,"signed link")
                check(http.post(url+"/download-link",headers=other).status_code==404,"signed link ownership")
                download=http.get(link.json()["url"])
                check(download.status_code==200 and download.content==file.content,"same PNG bytes")
                check(http.get(link.json()["url"]+"bad").status_code==403,"bad signature")
                with Image.open(io.BytesIO(file.content)) as im:
                    im.load()
                    check(im.format=="PNG","format")
                    size=list(im.size)
                    check(size==[1024,1024],"image canvas")
                    if preview:
                        import base64
                        im.thumbnail((144,144))
                        thumb=io.BytesIO()
                        im.convert("RGB").save(thumb,format="JPEG",quality=65)
                        # Synthetic provider output only; no customer content.
                        print("WEB_PHOTO_PREVIEW "+name+" "+base64.b64encode(thumb.getvalue()).decode(),flush=True)
                report={"stage":name,"success":True,"model":provider.client.model,"size":size,"png_bytes":len(file.content),"quote":price,"download":True,"history":True,"ownership":True,"idempotent":True,"isolated_db":True,"customer_wallet_writes":False}
                print("WEB_PHOTO_ACCEPTANCE "+json.dumps(report,separators=(",",":")),flush=True)
                return file.content
            first=stage("create",{"model_id":"openai-images","prompt":"Professional studio product photograph: one cobalt blue cylindrical glass bottle on light gray background. Simple centered composition, no logos or lettering."},25)
            aid=upload(first)
            edit={"model_id":"openai-images","prompt":"Change the blue bottle to emerald green glass. Keep the same shape, cap, composition, background and lighting. No lettering.","asset_ids":[aid]}
            check(http.post("/api/v1/generations/estimate",headers=other,json={"kind":"image","payload":edit}).status_code==409,"foreign asset")
            second=stage("edit",edit,40)
            check(len(http.get("/api/v1/tasks",headers=headers).json())==2,"history count")
            check(wallet.balance(1)==35,"exact paid test debits")
            return {"success":True,"stages":2,"isolated_balance":35,"customer_wallet_writes":False}
    finally:
        db.dispose()

def main():
    # Separate subprocess: never change the environment of the serving process.
    from app.config import RuntimeConfig
    from app.providers.openai import OpenAIImageClient
    from app.providers.images import ImageProvider
    from openai import OpenAI
    cfg=RuntimeConfig.from_env()
    if not cfg.openai_api_key or cfg.openai_image_model!="gpt-image-2.6-flare" or cfg.openai_base_url.rstrip("/") not in {"","https://api.openai.com/v1"}:
        raise ValueError("Exact direct Flare contract required")
    with TemporaryDirectory(prefix="photo-acceptance-") as tmp:
        os.environ.update({"DATA_DIR":tmp,"WEB_DURABLE_MEDIA_ENABLED":"0","WEB_TELEGRAM_ENTITLEMENTS_ENABLED":"0","WEB_SHARED_WALLET_OWNER_PILOT":"0","WEB_SHARED_WALLET_WRITE_ENABLED":"0"})
        provider=ImageProvider(OpenAIImageClient(OpenAI(api_key=cfg.openai_api_key,timeout=100,max_retries=0),cfg.openai_image_model),"openai-images")
        result=exercise(provider,tmp,preview=True)
        print("WEB_PHOTO_ACCEPTANCE_SUMMARY "+json.dumps(result,separators=(",",":")),flush=True)

if __name__=="__main__":
    try:
        main()
    except Exception as exc:
        # Only a controlled assertion label, never provider response bodies.
        print("WEB_PHOTO_ACCEPTANCE_SUMMARY "+json.dumps({"success":False,"error_type":type(exc).__name__,"check":str(exc) if isinstance(exc,AssertionError) else None}),flush=True)
