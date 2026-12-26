"""Read-only signed retail pricing snapshot; no wholesale costs or wallet actions."""
import hmac
import json
import re
import time
import tornado.web
from .web_entitlements import bridge_mac

# Public scenario references match the commercial Telegram menu. A Web
# implementation may still differ in provider, quality, duration or operation.
UNIT_REFERENCES={
    "openai_image_medium":"IMG_COST_USD",
    "midjourney_fast":"MIDJOURNEY_UNIT_COST_USD",
    "image_processing":"IMG_PROCESS_COST_USD",
    "selfie":"AI_SELFIE_UNIT_COST_USD",
    "suno":"SUNO_COST_USD",
    "avatar":"AVATAR_UNIT_COST_USD",
    "faceswap_fast":"FACESWAP_FAST_COST_USD",
    "faceswap_premium":"FACESWAP_PREMIUM_COST_USD",
    "presentation_render":"PRESENTATION_RENDER_COST_USD",
}
VIDEO_REFERENCES=(
    ("kling",5,""),("kling",10,""),
    ("seedance",4,""),("seedance",8,""),("seedance",15,""),
    ("veo",8,""),("runway",5,"gen4.5"),("runway",10,"gen4.5"),
    ("runway",5,"gen4_turbo"),("runway",10,"gen4_turbo"),
)

def positive_int(value):
    # Reject unexpected fractions, booleans and nonfinite values.
    if isinstance(value,bool) or int(value)!=value or not 0<int(value)<=1000000:
        raise ValueError("Invalid retail price")
    return int(value)

def snapshot(runtime, catalog):
    packages=[{"credits":positive_int(p.credits),"amount_rub":positive_int(p.rub)} for p in catalog()]
    if len(packages)!=3 or len({p["credits"] for p in packages})!=3:
        raise ValueError("Invalid package catalog")
    result={}
    for key,name in UNIT_REFERENCES.items():
        try:
            result[key]=positive_int(runtime["_retail_credits"](runtime[name]))
        except (ValueError,TypeError,KeyError,OverflowError,ArithmeticError):
            result[key]=None
    for engine,seconds,model in VIDEO_REFERENCES:
        key=f"{engine}:{model or 'default'}:{seconds}"
        try:
            cost=runtime["_video_provider_cost_usd"](engine,seconds,model)
            result[key]=positive_int(runtime["_retail_credits"](cost))
        except (ValueError,TypeError,KeyError,OverflowError,ArithmeticError):
            result[key]=None
    # Only public model identifiers and the endpoint classification are returned.
    # No URLs, API keys, or upstream account information.
    def model_value(key):
        value=runtime.get(key)
        return value if isinstance(value,str) and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,95}",value) else None
    image_model=model_value("IMAGES_MODEL")
    quality=model_value("OPENAI_IMAGE_QUALITY")
    image_contract={"model":image_model,"quality":quality,
        "official_endpoint":str(runtime.get("IMAGES_BASE_URL","")).rstrip("/")=="https://api.openai.com/v1",
        "single_request":image_model=="gpt-image-2.6-flare",
        "size":"1024x1024","complexity":"low" if image_model=="gpt-image-2.6-flare" else None}
    return {"ok":True,"version":1,"packages":packages,"retail_references":result,
            "image_contract":image_contract,"selfie_model":model_value("COMET_IMAGE_EDIT_MODEL"),
            "credit_scale_v1":runtime.get("NEYRONIX_USD_CREDITS_ENABLED") is True}

def make_handler(token,runtime,catalog):
    class Handler(tornado.web.RequestHandler):
        def set_default_headers(self):
            self.set_header("Cache-Control","private, no-store")
            self.set_header("Content-Type","application/json")
        def post(self):
            body=self.request.body
            stamp=self.request.headers.get("X-Neyronix-Timestamp","")
            nonce=self.request.headers.get("X-Neyronix-Nonce","")
            sig=self.request.headers.get("X-Neyronix-Signature","")
            if not (token and len(body)<=128 and re.fullmatch(r"[0-9]{10}",stamp) and abs(time.time()-int(stamp))<=60 and re.fullmatch(r"[a-f0-9]{32}",nonce) and hmac.compare_digest(sig,bridge_mac(token,"pricing-request",stamp,nonce,body))):
                raise tornado.web.HTTPError(403)
            try:
                if json.loads(body)!={"op":"snapshot"}:
                    raise ValueError("Invalid operation")
                result=snapshot(runtime,catalog)
            except (ValueError,TypeError,KeyError,OverflowError,ArithmeticError):
                raise tornado.web.HTTPError(503)
            raw=json.dumps(result,separators=(",",":")).encode()
            self.set_header("X-Neyronix-Signature",bridge_mac(token,"pricing-response",stamp,nonce,raw))
            self.finish(raw)
    return Handler
