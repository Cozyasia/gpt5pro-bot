"""Explicit one-shot provider validation; no wallet mutations or customer inputs."""
import json
import os
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from app.services.image_smoke import synthetic_reference, _nano, _marketplace

SCRIPT = ("Представляем новый флакон для ежедневного ухода. Удобная форма позволяет "
          "держать его в руке, а аккуратный дизайн подходит для современной ванной комнаты. "
          "Рассмотрите упаковку и выберите подходящий вариант для себя.")

def speech_probe():
    from app.services.realtime_speech import realtime_speech
    metrics={}
    audio=realtime_speech(SCRIPT,"coral",advertising=True,timeout=60,metrics=metrics)
    if not audio or not 8 <= metrics.get("duration_seconds",0) <= 45 or not metrics.get("script_match"):
        raise ValueError("Speech validation failed")
    return {"success":True,**metrics,"mp3_bytes":len(audio)}

def edit_probe(settings):
    from openai import OpenAI
    from app.providers.openai import OpenAIImageClient
    from app.services.image_usage import usage_summary
    if not settings.openai_api_key or settings.openai_base_url.rstrip("/") not in {"","https://api.openai.com/v1"}:
        raise ValueError("Direct provider unavailable")
    adapter=OpenAIImageClient(OpenAI(api_key=settings.openai_api_key,timeout=65,max_retries=0),settings.openai_image_model)
    with tempfile.TemporaryDirectory(prefix="edit-cost-probe-") as tmp:
        path=Path(tmp)/"ref.png"
        path.write_bytes(synthetic_reference())
        response=adapter.request_image("Keep the bottle and change only the background to light cream.",str(path),"image/png")
        result=adapter._result(response)
        if not result["url"].startswith("data:image/"):
            raise ValueError("Expected inline image")
        return {"success":True,"usage":usage_summary("openai",adapter.model,"edit",response)}

def _once(mount,name,fn):
    marker=mount/(".provider-cost-20261213-v1-"+name)
    try:
        fd=os.open(marker,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
    except FileExistsError:
        return
    os.close(fd)
    try:
        result=fn()
    except Exception as exc:
        result={"success":False,"error_type":type(exc).__name__}
    print("WEB_PROVIDER_COST_PROBE "+json.dumps({"stage":name,**result},separators=(",",":")),flush=True)

def run(settings,providers,mount=Path("/data")):
    if not mount.is_mount():
        raise RuntimeError("Persistent disk required")
    specs=(("speech",speech_probe),("direct_edit",lambda:edit_probe(settings)),
           ("nano",lambda:_nano(settings)),("marketplace",lambda:_marketplace(settings,providers)))
    # Independent requests, at most four explicitly authorized test calls.
    # No automatic repeats, and no production customer assets are involved.
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures=[pool.submit(_once,mount,name,fn) for name,fn in specs]
        for future in futures:
            future.result()
