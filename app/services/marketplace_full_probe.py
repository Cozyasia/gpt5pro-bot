"""Explicit, one-shot full product package probe. No customer data or wallet writes."""
import io
import json
import os
import tempfile
from pathlib import Path
from uuid import uuid4

from PIL import Image
from app.providers.base import ProviderRequest
from app.providers.comet import CometOpenAIImageClient
from app.providers.marketplace import MarketplaceProvider
from app.services.image_smoke import synthetic_reference


def full_package(settings, provider):
    if not settings.comet_api_key or settings.comet_base_url.rstrip("/")!="https://api.cometapi.com":
        raise ValueError("Verified Comet endpoint unavailable")
    if provider.model!="gpt-image-2.6-sunburst":
        raise ValueError("Unexpected marketplace model")
    with tempfile.TemporaryDirectory(prefix="neyronix-package-probe-") as directory:
        path=Path(directory)/"bottle.png"
        path.write_bytes(synthetic_reference())
        adapter=MarketplaceProvider(CometOpenAIImageClient(settings.comet_api_key,settings.comet_base_url,timeout_s=65),
            model_allowlist=(provider.model,),edit_model_allowlist=(provider.model,),credits=12,data_dir=directory)
        result=adapter.create(ProviderRequest("marketplace",{
            "task_id":str(uuid4()),"user_id":0,"marketplace":"wildberries","output":"complete",
            "asset_ids":["synthetic-reference"],"reference_paths":[str(path)],"reference_mime_types":["image/png"],
            "brief":"Флакон. Цвет: синий. Материал: пластик.","shot_roles":["angle","detail","lifestyle"]
        })).output
        images=result["images"]
        if len(images)!=5 or images[-1]["label"]!="Инфографика":
            raise ValueError("Incomplete package")
        sizes=[]
        for item in images:
            with Image.open(item["path"]) as im:
                sizes.append(list(im.size))
                if im.size!=(1200,1600) or im.format!="PNG":
                    raise ValueError("Unexpected image canvas")
                im.verify()
        return {"success":True,"model":provider.model,"images":len(images),"sizes":sizes,"wallet_writes":False}


def run(settings,providers,mount=Path("/data")):
    if not mount.is_mount():
        raise RuntimeError("Persistent disk required")
    marker=mount/".marketplace-full-probe-20261213-v1"
    try:
        fd=os.open(marker,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
    except FileExistsError:
        return
    os.close(fd)
    try:
        result=full_package(settings,providers["marketplace"])
    except Exception as exc:
        result={"success":False,"error_type":type(exc).__name__}
    print("WEB_MARKETPLACE_FULL_PROBE "+json.dumps(result,separators=(",",":")),flush=True)
