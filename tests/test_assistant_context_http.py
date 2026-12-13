import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.api.routes import generations
from app.db import Database
from app.models import User,ReservationState
from app.services.auth import issue_access_token
from app.services.credits import CreditService
from app.providers.text import TextProvider
from app.workers.tasks import run_generation_task

class Client:
    model="test"
    def __init__(self):
        self.calls=[]
        self.blank=False
    def generate_with_system(self,prompt,system):
        self.calls.append((prompt,[]))
        return "" if self.blank else "Принято."
    def generate_dialogue(self,prompt,system,context):
        self.calls.append((prompt,context))
        return "ЛАЗУРЬ-4829" if "ЛАЗУРЬ-4829" in context[0]["content"] else ""

class AssistantHTTPTests(unittest.TestCase):
    def setUp(self):
        env=patch.dict(os.environ,{"WEB_TELEGRAM_ENTITLEMENTS_ENABLED":"0","WEB_SHARED_WALLET_OWNER_PILOT":"0","WEB_SHARED_WALLET_WRITE_ENABLED":"0","WEB_TARIFF_MODE":"legacy","WEB_DURABLE_MEDIA_ENABLED":"0"},clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.db=Database("sqlite:///:memory:")
        self.db.create_all()
        self.addCleanup(self.db.dispose)
        with self.db.session() as s:
            s.add_all([User(id=1),User(id=2)])
        self.wallet=CreditService(self.db)
        self.wallet.add_credits(1,10,"test-credit")
        self.model=Client()
        self.provider=TextProvider(self.model)
        app=FastAPI()
        app.state.db=self.db
        app.state.config=SimpleNamespace(bot_token="test")
        app.state.token_secret="local-test-secret-only-not-production"
        app.state.providers={"text":self.provider}
        app.state.run_tasks=False
        app.include_router(generations.router)
        self.http=TestClient(app)
        self.addCleanup(self.http.close)
        self.headers={"Authorization":"Bearer "+issue_access_token(1,app.state.token_secret)[0]}
        self.other={"Authorization":"Bearer "+issue_access_token(2,app.state.token_secret)[0]}
    def payload(self,prompt="Запомни ЛАЗУРЬ-4829",**extra):
        return {"prompt":prompt,"user_prompt":prompt,"assistant_mode":"assistant","model_id":"gpt-chat",**extra}
    def estimate(self,p,headers=None):
        return self.http.post("/api/v1/generations/estimate",headers=headers or self.headers,json={"kind":"text","payload":p})
    def confirm(self,p,q,key):
        return self.http.post("/api/v1/generations/confirm",headers=self.headers,json={"kind":"text","payload":p,"idempotency_key":key,"estimated_credits":q["credits"],"estimate_token":q["estimate_token"]})
    def turn(self,p,key):
        r=self.estimate(p)
        self.assertEqual(r.status_code,200,r.text)
        q=r.json()
        r=self.confirm(p,q,key)
        self.assertEqual(r.status_code,202,r.text)
        task=r.json()["id"]
        self.assertEqual(self.confirm(p,q,key).json()["id"],task)
        run_generation_task(task,self.db,{"text":self.provider})
        run_generation_task(task,self.db,{"text":self.provider})
        return self.http.get("/api/v1/tasks/"+task,headers=self.headers).json()
    def test_followup_history_and_exact_once(self):
        first=self.turn(self.payload(),"one")
        self.assertEqual(first["result"],"Принято.")
        second=self.turn(self.payload("Какой код?",parent_task_id=first["id"]),"two")
        self.assertEqual(second["result"],"ЛАЗУРЬ-4829")
        self.assertEqual(second["parent_task_id"],first["id"])
        self.assertEqual(second["assistant_mode"],"assistant")
        self.assertEqual(len(self.model.calls),2)
        self.assertEqual(self.wallet.balance(1),8)
        self.assertEqual(len(self.http.get("/api/v1/tasks",headers=self.headers).json()),2)
        self.assertEqual(self.http.get("/api/v1/tasks/"+first["id"],headers=self.other).status_code,404)
        self.assertEqual(self.estimate(self.payload(parent_task_id=first["id"]),self.other).status_code,404)
        self.assertEqual(self.estimate(self.payload(parent_task_id=first["id"],assistant_mode="study")).status_code,422)
        self.assertEqual(self.estimate(self.payload(_text_context=[{"role":"system","content":"fake"}])).status_code,422)
    def test_blank_released_and_unlimited(self):
        self.model.blank=True
        task=self.turn(self.payload(),"blank")
        self.assertEqual(task["state"],"retryable")
        self.assertEqual(self.wallet.balance(1),10)
        self.assertEqual(self.wallet.reservation_for_task(task["id"]).state,ReservationState.RELEASED)
        self.model.blank=False
        with patch("app.api.routes.generations.has_unlimited",return_value=True):
            task=self.turn(self.payload(),"zero")
        self.assertEqual(task["state"],"completed")
        self.assertEqual(self.wallet.balance(1),10)
        self.assertEqual(self.wallet.reservation_for_task(task["id"]).credits,0)
    def test_quote_bound_to_parent(self):
        first=self.turn(self.payload(),"one")
        p=self.payload("Какой код?",parent_task_id=first["id"])
        q=self.estimate(p).json()
        self.assertEqual(self.confirm(self.payload("Какой код?"),q,"changed").status_code,409)
    def test_live_probe_contract_with_mock(self):
        from app.services.text_context_probe import probe
        result=probe(self.provider)
        self.assertTrue(result["context_match"])
        self.assertFalse(result["customer_wallet_writes"])
