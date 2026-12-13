import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image,ImageDraw
from app.api.routes import generations,projects
from app.db import Database
from app.models import User,ReservationState
from app.services.auth import issue_access_token
from app.services.credits import CreditService
from app.providers.work_tools import WorkAnalysisProvider
from app.workers.tasks import run_generation_task

class StudyFileTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env=patch.dict(os.environ,{"DATA_DIR":self.tmp.name,"WEB_TELEGRAM_ENTITLEMENTS_ENABLED":"0","WEB_SHARED_WALLET_OWNER_PILOT":"0","WEB_SHARED_WALLET_WRITE_ENABLED":"0","WEB_TARIFF_MODE":"legacy","WEB_DURABLE_MEDIA_ENABLED":"0"},clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.db=Database("sqlite:///:memory:")
        self.db.create_all()
        self.addCleanup(self.db.dispose)
        with self.db.session() as s:
            s.add_all([User(id=1),User(id=2)])
        self.wallet=CreditService(self.db)
        self.wallet.add_credits(1,10,"test-credit")
        self.calls=[]
        self.blank=False
        def generate(**kw):
            self.calls.append(kw)
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="" if self.blank else "7 + 5 = 12"))])
        fake=SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=generate)))
        self.provider=WorkAnalysisProvider(fake,"test-text","test-vision")
        app=FastAPI()
        app.state.db=self.db
        app.state.config=SimpleNamespace(bot_token="test",data_dir=self.tmp.name)
        app.state.token_secret="local-test-secret-only-not-production"
        app.state.providers={"work_analysis":self.provider}
        app.state.run_tasks=False
        for router in (projects.router,generations.router):
            app.include_router(router)
        self.http=TestClient(app)
        self.addCleanup(self.http.close)
        self.headers={"Authorization":"Bearer "+issue_access_token(1,app.state.token_secret)[0]}
        self.other={"Authorization":"Bearer "+issue_access_token(2,app.state.token_secret)[0]}
    def upload(self,filename,mime,raw):
        r=self.http.post("/api/v1/projects",headers=self.headers,json={"name":"Synthetic study"})
        self.assertEqual(r.status_code,201,r.text)
        project=r.json()["id"]
        r=self.http.post(f"/api/v1/projects/{project}/assets",headers=self.headers,json={"filename":filename,"mime_type":mime,"size_bytes":len(raw)})
        self.assertEqual(r.status_code,201,r.text)
        a=r.json()
        r=self.http.post(a["upload_url"],headers=self.headers,files={"file":(filename,raw,mime)})
        self.assertEqual(r.status_code,200,r.text)
        return {"prompt":"Реши задачу по шагам","work_workflow":"study_file","asset_ids":[a["id"]]}
    def estimate(self,p,headers=None):
        return self.http.post("/api/v1/generations/estimate",headers=headers or self.headers,json={"kind":"work_analysis","payload":p})
    def turn(self,p,key):
        r=self.estimate(p)
        self.assertEqual(r.status_code,200,r.text)
        q=r.json()
        r=self.http.post("/api/v1/generations/confirm",headers=self.headers,json={"kind":"work_analysis","payload":p,"idempotency_key":key,"estimated_credits":q["credits"],"estimate_token":q["estimate_token"]})
        self.assertEqual(r.status_code,202,r.text)
        tid=r.json()["id"]
        run_generation_task(tid,self.db,{"work_analysis":self.provider})
        run_generation_task(tid,self.db,{"work_analysis":self.provider})
        return self.http.get("/api/v1/tasks/"+tid,headers=self.headers).json()
    def test_document_and_photo(self):
        import io
        p=self.upload("task.txt","text/plain",b"7 + 5 = ?")
        a=self.turn(p,"doc")
        self.assertEqual(a["state"],"completed",a)
        self.assertEqual(a["work_workflow"],"study_file")
        self.assertEqual(a["result"]["text"],"7 + 5 = 12")
        self.assertIn("преподаватель",self.calls[-1]["messages"][0]["content"])
        self.assertIn("7 + 5",self.calls[-1]["messages"][1]["content"])
        self.assertEqual(self.estimate(p,self.other).status_code,422)
        self.assertEqual(self.estimate({**p,"work_workflow":"unknown"}).status_code,422)
        buf=io.BytesIO()
        Image.new("RGB",(256,128),"white").save(buf,format="PNG")
        p=self.upload("task.png","image/png",buf.getvalue())
        with patch("app.api.routes.generations.has_unlimited",return_value=True):
            b=self.turn(p,"photo")
        self.assertEqual(b["state"],"completed",b)
        self.assertEqual(self.calls[-1]["model"],"test-vision")
        self.assertEqual(self.calls[-1]["messages"][1]["content"][1]["type"],"image_url")
        self.assertEqual(len(self.calls),2)
        self.assertEqual(self.wallet.balance(1),8)
    def test_empty_result_releases_credit(self):
        self.blank=True
        p=self.upload("task.txt","text/plain",b"7 + 5 = ?")
        a=self.turn(p,"blank")
        self.assertEqual(a["state"],"retryable")
        self.assertEqual(self.wallet.reservation_for_task(a["id"]).state,ReservationState.RELEASED)
        self.assertEqual(self.wallet.balance(1),10)
