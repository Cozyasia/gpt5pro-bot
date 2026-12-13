"""Opt-in real two-turn text probe on a private temporary database."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from app.db import Database
from app.models import User, TaskState
from app.services.tasks import TaskService
from app.services.credits import CreditService
from app.workers.tasks import run_generation_task

def probe(provider):
    if not provider.available or not callable(getattr(provider.client,"generate_dialogue",None)):
        raise ValueError("Native dialogue provider unavailable")
    with TemporaryDirectory(prefix="neyronix-text-probe-") as tmp:
        db=Database("sqlite:///"+str(Path(tmp)/"text.sqlite"))
        try:
            db.create_all()
            with db.session() as s:
                s.add(User(id=1))
            svc=TaskService(db)
            wallet=CreditService(db)
            def turn(key,prompt,parent=None):
                payload={"model_id":"gpt-chat","assistant_mode":"assistant","prompt":prompt,"user_prompt":prompt}
                if parent:
                    payload["parent_task_id"]=parent
                task=svc.create_task(1,"text",payload,key)
                wallet.reserve(1,task.id,0,allow_zero=True)
                svc.transition(task.id,TaskState.READY_FOR_CONFIRMATION)
                svc.transition(task.id,TaskState.QUEUED)
                run_generation_task(task.id,db,{"text":provider})
                result=svc.get_task(task.id,1)
                if result.state is not TaskState.COMPLETED:
                    raise ValueError("Text probe not completed")
                return result
            a=turn("first","Запомни контрольный код ЛАЗУРЬ-4829. Ответь только: Принято.")
            b=turn("second","Какой контрольный код я попросил запомнить? Ответь только кодом.",a.id)
            if not isinstance(b.result,str) or b.result.strip().strip('"«»` .').upper()!="ЛАЗУРЬ-4829":
                raise ValueError("Context check failed")
            if wallet.balance(1)!=0 or len(wallet.ledger(1))!=2:
                raise ValueError("Unexpected local test settlement")
            return {"success":True,"model":getattr(provider.client,"model",None),"turns":2,"context_match":True,"isolated_db":True,"customer_wallet_writes":False}
        finally:
            db.dispose()

def run(providers,mount=Path("/data")):
    if not mount.is_mount():
        raise RuntimeError("Persistent disk required")
    try:
        fd=os.open(mount/".text-context-probe-20261214-v1",os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
    except FileExistsError:
        return
    os.close(fd)
    try:
        result=probe(providers["text"])
    except Exception as exc:
        result={"success":False,"error_type":type(exc).__name__}
    print("WEB_TEXT_CONTEXT_PROBE "+json.dumps(result,ensure_ascii=True,separators=(",",":")),flush=True)
