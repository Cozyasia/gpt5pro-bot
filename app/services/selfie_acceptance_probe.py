"""Synthetic reference and real selfie through isolated HTTP and worker pipeline."""
import os,io,json,base64
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from PIL import Image
from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.api.routes import generations,projects,selfie
from app.db import Database
from app.models import User
from app.services.auth import issue_access_token
from app.services.credits import CreditService
from app.workers.tasks import run_generation_task

def check(ok,label):
    if not ok: raise AssertionError(label)

def thumbnail(name,raw):
    with Image.open(io.BytesIO(raw)) as im:
        im.thumbnail((256,256))
        buf=io.BytesIO()
        im.convert("RGB").save(buf,format="JPEG",quality=65)
    print("WEB_SELFIE_PREVIEW "+name+" "+base64.b64encode(buf.getvalue()).decode(),flush=True)

def exercise(provider,root,raw,preview=False):
    db=Database("sqlite:///"+str(Path(root)/"selfie-test.sqlite"))
    try:
        db.create_all()
        with db.session() as s:
            s.add_all([User(id=1),User(id=2)])
        wallet=CreditService(db)
        wallet.add_credits(1,100,"synthetic-only")
        app=FastAPI()
        app.state.db=db
        app.state.config=SimpleNamespace(bot_token="synthetic",data_dir=root)
        app.state.token_secret="isolated-selfie-acceptance-secret"
        app.state.providers={"selfie":provider}
        app.state.run_tasks=False
        for router in (projects.router,generations.router,selfie.router):
            app.include_router(router)
        headers={"Authorization":"Bearer "+issue_access_token(1,app.state.token_secret)[0]}
        other={"Authorization":"Bearer "+issue_access_token(2,app.state.token_secret)[0]}
        with TestClient(app) as http:
            p=http.post("/api/v1/projects",headers=headers,json={"name":"Synthetic portrait"})
            check(p.status_code==201,"project")
            pid=p.json()["id"]
            r=http.post(f"/api/v1/projects/{pid}/assets",headers=headers,json={"filename":"portrait.png","mime_type":"image/png","size_bytes":len(raw)})
            check(r.status_code==201,"asset")
            a=r.json()
            check(http.post(a["upload_url"],headers=headers,files={"file":("portrait.png",raw,"image/png")}).status_code==200,"upload")
            payload={"project_id":pid,"asset_ids":[a["id"]],"reference_asset_id":a["id"],"preset":"celebrity","prompt":"A friendly fictional fan selfie with Keanu Reeves in a hotel lobby, both smiling naturally, preserve the reference person's face. No text."}
            def estimate(p,h=headers):
                return http.post("/api/v1/generations/estimate",headers=h,json={"kind":"selfie","payload":p})
            check(estimate(payload,other).status_code==409,"foreign asset")
            check(estimate({**payload,"reference_path":"/tmp/fake"}).status_code==422,"path injection")
            check(estimate({**payload,"preset":"unknown"}).status_code==422,"preset")
            r=estimate(payload)
            check(r.status_code==200,"estimate")
            q=r.json()
            check(q["credits"]==45,"quote")
            params={"kind":"selfie","payload":payload,"estimated_credits":45,"estimate_token":q["estimate_token"],"idempotency_key":"selfie-probe"}
            r=http.post("/api/v1/generations/confirm",headers=headers,json=params)
            check(r.status_code==202,"confirm")
            tid=r.json()["id"]
            check(http.post("/api/v1/generations/confirm",headers=headers,json=params).json()["id"]==tid,"repeat confirm")
            run_generation_task(tid,db,{"selfie":provider})
            run_generation_task(tid,db,{"selfie":provider})
            task=http.get("/api/v1/tasks/"+tid,headers=headers).json()
            check(task["state"]=="completed","completed")
            url=task["result"]["image_url"]
            check("image_path" not in task["result"],"private path")
            check(http.get(url,headers=other).status_code==404,"ownership")
            f=http.get(url,headers=headers)
            check(f.status_code==200 and f.headers["content-type"]=="image/png","preview")
            link="/api/v1/selfie/tasks/"+tid+"/download-link"
            check(http.post(link,headers=other).status_code==404,"download ownership")
            signed=http.post(link,headers=headers)
            check(signed.status_code==200,"signed link")
            d=http.get(signed.json()["url"])
            check(d.status_code==200 and d.content==f.content,"download bytes")
            check(http.get(signed.json()["url"]+"bad").status_code==403,"bad signature")
            with Image.open(io.BytesIO(f.content)) as im:
                im.load()
                check(im.format=="PNG","format")
                size=list(im.size)
            check(wallet.balance(1)==55,"exact debit")
            check(len(http.get("/api/v1/tasks",headers=headers).json())==1,"history")
            if preview:
                thumbnail("reference",raw)
                thumbnail("result",f.content)
            return {"success":True,"model":provider.client.model,"size":size,"png_bytes":len(f.content),"quote":45,"history":True,"download":True,"ownership":True,"idempotent":True,"customer_wallet_writes":False}
    finally: db.dispose()

def main():
    from app.providers.selfie import SelfieProvider
    from app.config import RuntimeConfig
    from app.providers.openai import OpenAIImageClient
    from openai import OpenAI
    cfg=RuntimeConfig.from_env()
    provider=SelfieProvider.from_env()
    if provider.provider_name!="comet-nano-banana" or provider.client.model!="gemini-nano-banana-2.1" or provider.client.base_url!="https://api.cometapi.com" or cfg.openai_base_url.rstrip("/") not in {"","https://api.openai.com/v1"}:
        raise ValueError("Exact verified model required")
    with TemporaryDirectory(prefix="selfie-probe-") as tmp:
        os.environ.update({"DATA_DIR":tmp,"WEB_DURABLE_MEDIA_ENABLED":"0","WEB_TELEGRAM_ENTITLEMENTS_ENABLED":"0","WEB_SHARED_WALLET_OWNER_PILOT":"0","WEB_SHARED_WALLET_WRITE_ENABLED":"0"})
        client=OpenAIImageClient(OpenAI(api_key=cfg.openai_api_key,timeout=100,max_retries=0),"gpt-image-2.6-flare")
        output=client.generate("A realistic head and shoulders smartphone portrait of an invented 35-year-old adult man, short curly brown hair, round black glasses, light stubble, neutral gray shirt, ordinary neutral background. Fictional person, not a celebrity.")
        raw=base64.b64decode(output["url"].split(",",1)[1],validate=True)
        im=Image.open(io.BytesIO(raw))
        buf=io.BytesIO()
        im.convert("RGB").save(buf,format="PNG")
        provider.client.timeout=100
        print("WEB_SELFIE_ACCEPTANCE "+json.dumps(exercise(provider,tmp,buf.getvalue(),True),separators=(",",":")),flush=True)

if __name__=="__main__":
    try: main()
    except Exception as exc:
        print("WEB_SELFIE_ACCEPTANCE "+json.dumps({"success":False,"error_type":type(exc).__name__,"check":str(exc) if isinstance(exc,AssertionError) else None}),flush=True)
