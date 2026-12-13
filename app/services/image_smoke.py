"""Opt-in real provider probes using synthetic product images only.

Each stage attempts once per persistent marker; no user records, prompts,
credentials, provider response bodies or image data appear in logs.
"""
import base64
import io
import os
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw


def synthetic_reference():
    im=Image.new("RGB",(512,512),"#e6e9ec")
    d=ImageDraw.Draw(im)
    d.rounded_rectangle((190,130,320,420),radius=22,fill="#314958")
    d.rectangle((217,85,293,145),fill="#172b35")
    d.rectangle((205,230,305,330),fill="#dedbd1")
    out=io.BytesIO()
    im.save(out,format="PNG")
    return out.getvalue()


def _direct(settings):
    from openai import OpenAI
    from app.providers.openai import OpenAIImageClient, IMAGE_REPLACEMENT_MODEL, normalize_generated_image
    if not settings.openai_api_key or settings.openai_base_url.rstrip("/") not in {"","https://api.openai.com/v1"}:
        raise ValueError("Direct provider unavailable")
    model=settings.openai_image_model
    if model in {"gpt-image-1","gpt-image-1-mini","gpt-image-1.5","chatgpt-image-latest","dall-e-2","dall-e-3"}:
        model=IMAGE_REPLACEMENT_MODEL
    adapter=OpenAIImageClient(OpenAI(api_key=settings.openai_api_key,timeout=100,max_retries=0),model)
    response=adapter.request_image("A single plain dark blue cosmetic bottle on a light grey studio background. No text. Product photograph.")
    if not response.data or len(response.data)!=1:
        raise ValueError("Missing image")
    result=normalize_generated_image(response.data[0])
    if not result.startswith("data:image/"):
        raise ValueError("Probe expected inline image")
    # Old SDK stores newer usage fields as extra attributes. Report only
    # nonnegative aggregate integer usage, never the underlying response.
    usage=getattr(response,"usage",None) or {}
    if hasattr(usage,"model_dump"):
        usage=usage.model_dump()
    counters={}
    if isinstance(usage,dict):
        for key in ("input_tokens","output_tokens","total_tokens"):
            if type(usage.get(key)) is int and usage[key]>=0:
                counters[key]=usage[key]
    return {"model":model,"configured_model":settings.openai_image_model,"success":True,"usage":counters}


def _nano(settings):
    from app.providers.selfie import CometSelfieClient, NANO_BANANA_REPLACEMENT_MODEL, verified_image
    if not settings.comet_api_key or settings.comet_base_url.rstrip("/")!="https://api.cometapi.com":
        raise ValueError("Comet endpoint unavailable")
    if os.getenv("COMET_IMAGE_EDIT_PATH","/v1beta/models/{model}:generateContent").strip()!="/v1beta/models/{model}:generateContent":
        raise ValueError("Custom image path requires separate verification")
    current=os.getenv("COMET_IMAGE_EDIT_MODEL","gemini-2.5-flash-image").strip()
    model=NANO_BANANA_REPLACEMENT_MODEL if current.startswith("gemini-2.5-flash-image") or current=="gemini-3.1-flash-image-preview" else current
    client=CometSelfieClient(settings.comet_api_key,settings.comet_base_url,model)
    client.timeout=100
    raw,_=client.generate(synthetic_reference(),"Change the background to warm beige. Keep the same bottle. Return one image.","image/png")
    verified_image(raw)
    return {"model":model,"configured_model":current,"success":True}


def _marketplace(settings,providers):
    from app.providers.comet import CometOpenAIImageClient
    from app.providers.marketplace import _image_bytes
    from app.providers.selfie import verified_image
    from neyrobot_prod.marketplace_profiles import marketplace_profile
    from neyrobot_prod.marketplace_assets import format_marketplace_image
    if not settings.comet_api_key or settings.comet_base_url.rstrip("/")!="https://api.cometapi.com":
        raise ValueError("Comet endpoint unavailable")
    model=providers["marketplace"].model
    if not model:
        raise ValueError("Marketplace model unavailable")
    client=CometOpenAIImageClient(settings.comet_api_key,settings.comet_base_url,timeout_s=100)
    with tempfile.TemporaryDirectory(prefix="image-smoke-") as tmp:
        path=Path(tmp)/"bottle.png"
        path.write_bytes(synthetic_reference())
        result=client.edit(model=model,prompt="Professional studio product photograph. Keep bottle geometry and label intact. Fill frame, no overlay text.",
            image_path=str(path),mime_type="image/png",size=marketplace_profile("wildberries").provider_size,quality="medium")
        raw,_=verified_image(_image_bytes(result["image_url"]))
        final=format_marketplace_image(raw,"wildberries")
        verified_image(final)
        with Image.open(io.BytesIO(final)) as im:
            if im.size!=(1200,1600):
                raise ValueError("Unexpected marketplace canvas")
    return {"model":model,"success":True,"canvas":"1200x1600"}


def run(settings,providers,mount=Path("/data")):
    import json
    if not mount.is_mount():
        raise RuntimeError("Persistent disk required")
    for name,fn in (("openai",lambda:_direct(settings)),("nano",lambda:_nano(settings)),("marketplace",lambda:_marketplace(settings,providers))):
        marker=mount/(".image-smoke-20261213-v1-"+name)
        try:
            fd=os.open(marker,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
        except FileExistsError:
            continue
        os.close(fd)
        try:
            result=fn()
        except Exception as exc:
            result={"success":False,"error_type":type(exc).__name__}
        print("WEB_IMAGE_SMOKE "+json.dumps({"stage":name,**result},separators=(",",":")),flush=True)
