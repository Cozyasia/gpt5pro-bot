"""Single-request direct image generation and staging parity diagnostics."""
import base64
import io
import json
import os
from pathlib import Path
from PIL import Image

MODEL="gpt-image-2.6-flare"
NANO="gemini-nano-banana-2.1"
LIMIT=12*1024*1024

def decode_image(value):
    if not isinstance(value,str) or not value or len(value)>((LIMIT+2)//3)*4:
        raise ValueError("Invalid image data")
    raw=base64.b64decode(value,validate=True)
    with Image.open(io.BytesIO(raw)) as im:
        if im.format not in {"PNG","JPEG","WEBP"} or not 1<=im.width*im.height<=4096*4096:
            raise ValueError("Invalid image")
        im.verify()
    return raw

def direct_image(client, prompt, model=MODEL):
    if not isinstance(prompt,str) or not 1<=len(prompt.strip())<=4000:
        raise ValueError("Invalid prompt")
    if str(client.base_url).rstrip("/")!="https://api.openai.com/v1":
        raise ValueError("Unverified direct image endpoint")
    response=client.with_options(max_retries=0).images.generate(model=model,prompt=prompt.strip(),
        size="1024x1024",n=1,extra_body={"quality":"medium","output_format":"png","complexity":"low"})
    if not response.data or len(response.data)!=1:
        raise ValueError("No single image")
    return decode_image(response.data[0].b64_json)

def _nano_result(payload):
    for candidate in payload.get("candidates",[]):
        for part in candidate.get("content",{}).get("parts",[]):
            if part.get("thought") is True:
                continue
            encoded=(part.get("inlineData") or part.get("inline_data") or {}).get("data")
            if encoded:
                return decode_image(encoded)
    raise ValueError("No Nano Banana image")

def probe_direct():
    from openai import OpenAI
    base=(os.getenv("OPENAI_IMAGE_BASE_URL") or "https://api.openai.com/v1").rstrip("/")
    key=os.getenv("OPENAI_IMAGE_KEY") or os.getenv("OPENAI_API_KEY")
    if not key or base!="https://api.openai.com/v1":
        raise ValueError("Direct image configuration not verified")
    client=OpenAI(api_key=key,base_url=base,max_retries=0,timeout=65)
    raw=direct_image(client,"A plain blue bottle on a cream background. Product photo. No text.")
    return {"model":MODEL,"success":bool(raw)}

def probe_nano():
    import httpx
    key=os.getenv("COMET_API_KEY")
    base=(os.getenv("COMET_BASE_URL") or "https://api.cometapi.com").rstrip("/")
    if not key or base!="https://api.cometapi.com":
        raise ValueError("Comet configuration not verified")
    buf=io.BytesIO()
    Image.new("RGB",(256,256),"#345c81").save(buf,format="PNG")
    payload={"contents":[{"role":"user","parts":[{"text":"Change the blue image to a green image."},
        {"inlineData":{"mimeType":"image/png","data":base64.b64encode(buf.getvalue()).decode()}}]}],
        "generationConfig":{"responseModalities":["TEXT","IMAGE"]}}
    with httpx.Client(timeout=65,follow_redirects=False,trust_env=False) as client:
        response=client.post(base+"/v1beta/models/"+NANO+":generateContent",json=payload,
            headers={"Authorization":"Bearer "+key})
        response.raise_for_status()
        raw=_nano_result(response.json())
    return {"model":NANO,"success":bool(raw)}

def run(mount=Path("/data")):
    if not mount.is_mount():
        raise RuntimeError("Persistent disk required")
    for name,probe in (("direct",probe_direct),("nano",probe_nano)):
        marker=mount/(".telegram-image-parity-20261213-v1-"+name)
        try:
            fd=os.open(marker,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
        except FileExistsError:
            continue
        os.close(fd)
        try:
            result=probe()
        except Exception as exc:
            result={"success":False,"error_type":type(exc).__name__}
        print("TELEGRAM_IMAGE_PARITY "+json.dumps({"stage":name,**result},separators=(",",":")),flush=True)

if __name__=="__main__":
    run()
