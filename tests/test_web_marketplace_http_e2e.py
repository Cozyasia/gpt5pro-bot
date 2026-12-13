"""Real HTTP route + worker + local SQLite tests; only provider responses are mocked."""
import base64
import io
import json
import os
import tempfile
import unittest
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from app.api.routes import generations, marketplace, projects
from app.db import Database
from app.models import User, ReservationState
from app.services.auth import issue_access_token
from app.services.credits import CreditService
from app.services.image_smoke import synthetic_reference
from app.providers.marketplace import MarketplaceProvider
from app.workers.tasks import run_generation_task

class ImageClient:
    available=True
    def __init__(self):
        self.calls=[]
        self.fail=False
    def edit(self,**kwargs):
        self.calls.append(kwargs["size"])
        if self.fail:
            raise RuntimeError("synthetic provider failure")
        return {"image_url":"data:image/png;base64,"+base64.b64encode(synthetic_reference()).decode()}

class WebMarketplaceE2E(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.rates={"image:gpt-image-2.6-sunburst:1200x1600:medium:edit:job":"0.12",
            "image:gpt-image-2.6-sunburst:1200x1200:medium:edit:job":"0.12",
            "local:marketplace-images:assembly:job":"0.03"}
        self.env=patch.dict(os.environ,{"DATA_DIR":self.tmp.name,"BOT_TOKEN":"test",
            "WEB_DURABLE_MEDIA_ENABLED":"0","WEB_TELEGRAM_ENTITLEMENTS_ENABLED":"0",
            "WEB_SHARED_WALLET_OWNER_PILOT":"0","WEB_SHARED_WALLET_WRITE_ENABLED":"0",
            "WEB_TARIFF_MODE":"strict","WEB_TARIFF_STRICT_KINDS":"marketplace",
            "WEB_VERIFIED_STAGE_COSTS_USD":json.dumps(self.rates)},clear=True)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.settle=patch("neyronix_pricing.settlement_inputs",return_value=(Decimal("6290")/Decimal("7000"),Decimal("100")))
        self.settle.start()
        self.addCleanup(self.settle.stop)
        self.db=Database("sqlite:///:memory:")
        self.db.create_all()
        self.addCleanup(self.db.dispose)
        with self.db.session() as s:
            s.add_all([User(id=1),User(id=2)])
        self.wallet=CreditService(self.db)
        self.wallet.add_credits(1,1000,"test-credit")
        self.image=ImageClient()
        self.provider=MarketplaceProvider(self.image,model_allowlist=("gpt-image-2.6-sunburst",),
            edit_model_allowlist=("gpt-image-2.6-sunburst",),credits=12,data_dir=self.tmp.name)
        app=FastAPI()
        app.state.db=self.db
        app.state.config=SimpleNamespace(bot_token="test",data_dir=self.tmp.name)
        app.state.token_secret="local-test-secret-only-not-production"
        app.state.providers={"marketplace":self.provider}
        app.state.run_tasks=False
        for router in (projects.router,generations.router,marketplace.router):
            app.include_router(router)
        self.client=TestClient(app)
        self.addCleanup(self.client.close)
        self.headers={"Authorization":"Bearer "+issue_access_token(1,app.state.token_secret)[0]}
        self.other={"Authorization":"Bearer "+issue_access_token(2,app.state.token_secret)[0]}
        self.payload=self.upload(self.headers)

    def upload(self,headers):
        r=self.client.post("/api/v1/projects",headers=headers,json={"name":"Synthetic product"})
        self.assertEqual(r.status_code,201,r.text)
        project=r.json()["id"]
        raw=synthetic_reference()
        r=self.client.post(f"/api/v1/projects/{project}/assets",headers=headers,
            json={"filename":"bottle.png","mime_type":"image/png","size_bytes":len(raw)})
        self.assertEqual(r.status_code,201,r.text)
        asset=r.json()
        r=self.client.post(asset["upload_url"],headers=headers,files={"file":("bottle.png",raw,"image/png")})
        self.assertEqual(r.status_code,200,r.text)
        return {"project_id":project,"asset_ids":[asset["id"]],"marketplace":"wildberries",
            "output":"complete","brief":"Флакон. Цвет: синий. Материал: пластик.",
            "shot_roles":["angle","detail","lifestyle"],"video_script":""}

    def estimate(self,payload=None,headers=None):
        return self.client.post("/api/v1/generations/estimate",headers=headers or self.headers,
            json={"kind":"marketplace","payload":payload or self.payload})
    def confirm(self,q,key="complete-1",payload=None,headers=None):
        return self.client.post("/api/v1/generations/confirm",headers=headers or self.headers,
            json={"kind":"marketplace","payload":payload or self.payload,"idempotency_key":key,
                  "estimated_credits":q["credits"],"estimate_token":q["estimate_token"]})
    def run_task(self,id):
        run_generation_task(id,self.db,{"marketplace":self.provider})

    def test_complete_download_exactly_once(self):
        e=self.estimate()
        self.assertEqual(e.status_code,200,e.text)
        q=e.json()
        self.assertEqual(q["credits"],150)
        c=self.confirm(q)
        self.assertEqual(c.status_code,202,c.text)
        id=c.json()["id"]
        self.assertEqual(self.wallet.balance(1),850)
        self.assertEqual(self.confirm(q).json()["id"],id)
        self.run_task(id)
        self.run_task(id)
        self.assertEqual(len(self.image.calls),4)
        self.assertEqual(self.wallet.balance(1),850)
        self.assertEqual(self.wallet.reservation_for_task(id).state,ReservationState.CAPTURED)
        result=self.client.get(f"/api/v1/tasks/{id}",headers=self.headers).json()
        self.assertEqual(result["state"],"completed",result)
        self.assertEqual(len(result["result"]["images"]),5)
        for i in range(5):
            url=f"/api/v1/marketplace/tasks/{id}/images/{i}"
            r=self.client.get(url,headers=self.headers)
            self.assertEqual(r.status_code,200,r.text[:200] if r.status_code!=200 else "")
            with Image.open(io.BytesIO(r.content)) as im:
                self.assertEqual(im.size,(1200,1600))
            self.assertEqual(self.client.get(url,headers=self.other).status_code,404)
        self.assertEqual(self.confirm(q).json()["id"],id)
        self.assertEqual(sum(r.kind=="generation" for r in self.wallet.ledger(1)),1)

    def test_failure_release_and_retry(self):
        self.image.fail=True
        q=self.estimate().json()
        id=self.confirm(q).json()["id"]
        self.run_task(id)
        self.assertEqual(self.wallet.balance(1),1000)
        self.assertEqual(self.wallet.reservation_for_task(id).state,ReservationState.RELEASED)
        self.image.fail=False
        r=self.client.post(f"/api/v1/tasks/{id}/retry",headers=self.headers)
        self.assertEqual(r.status_code,202,r.text)
        self.run_task(id)
        self.assertEqual(self.wallet.balance(1),850)

    def test_unlimited_and_tampered_quote(self):
        with patch("app.api.routes.generations.has_unlimited",return_value=True):
            q=self.estimate().json()
            self.assertEqual(q["credits"],0)
            changed={**self.payload,"brief":"Изменённый товар"}
            self.assertEqual(self.confirm(q,payload=changed).status_code,409)
            c=self.confirm(q)
            self.assertEqual(c.status_code,202,c.text)
            self.run_task(c.json()["id"])
        self.assertEqual(self.wallet.balance(1),1000)
        self.assertEqual(self.wallet.reservation_for_task(c.json()["id"]).credits,0)

    def test_cross_account_and_client_paths_rejected(self):
        self.assertEqual(self.estimate(headers=self.other).status_code,404)
        self.assertEqual(self.estimate({**self.payload,"reference_paths":["/data/private"]}).status_code,422)
        self.assertEqual(self.estimate({**self.payload,"asset_ids":[{}]}).status_code,422)
        other=self.upload(self.other)
        self.assertEqual(self.estimate({**self.payload,"asset_ids":other["asset_ids"]}).status_code,404)

    def test_insufficient_credit_has_no_provider_call(self):
        p=self.upload(self.other)
        q=self.estimate(p,self.other).json()
        r=self.confirm(q,payload=p,headers=self.other)
        self.assertEqual(r.status_code,402,r.text)
        self.assertEqual(len(self.image.calls),0)


    def test_real_probe_contract_with_mocked_provider(self):
        from app.services.marketplace_full_probe import full_package
        settings=SimpleNamespace(comet_api_key="test-key",comet_base_url="https://api.cometapi.com")
        with patch("app.services.marketplace_full_probe.CometOpenAIImageClient",return_value=self.image):
            result=full_package(settings,self.provider)
        self.assertTrue(result["success"])
        self.assertEqual(result["images"],5)
        self.assertEqual(result["sizes"],[[1200,1600]]*5)
        self.assertFalse(result["wallet_writes"])
        self.assertEqual(len(self.image.calls),4)
