"""Read-only comparison, never used to debit balances or validate payment receipts."""
import hmac
import json
import secrets
import time
import httpx
from app.services.telegram_entitlements import bridge_mac
from app.providers.base import ProviderRequest

URL="https://neyronix-bot-staging.onrender.com/internal/web-pricing/"

def fetch_snapshot(token):
    if not token:
        raise ValueError("Missing pricing relay credentials")
    stamp=str(int(time.time()))
    nonce=secrets.token_hex(16)
    raw=b'{"op":"snapshot"}'
    r=httpx.post(URL,content=raw,headers={"Content-Type":"application/json",
        "X-Neyronix-Timestamp":stamp,"X-Neyronix-Nonce":nonce,
        "X-Neyronix-Signature":bridge_mac(token,"pricing-request",stamp,nonce,raw)},
        timeout=8,follow_redirects=False,trust_env=False)
    r.raise_for_status()
    if len(r.content)>20000 or not hmac.compare_digest(r.headers.get("X-Neyronix-Signature",""),bridge_mac(token,"pricing-response",stamp,nonce,r.content)):
        raise ValueError("Invalid pricing response signature")
    data=r.json()
    if not isinstance(data,dict) or data.get("ok") is not True or data.get("version")!=1:
        raise ValueError("Invalid pricing response")
    return data

def validated_packages(items):
    if not isinstance(items,list) or len(items)!=3:
        raise ValueError("Invalid package catalog")
    result=[]
    for item in items:
        if not isinstance(item,dict) or set(item)!={"credits","amount_rub"} or any(type(v) is not int or not 0<v<=1000000 for v in item.values()):
            raise ValueError("Invalid package")
        result.append(dict(item))
    if len({x["credits"] for x in result})!=3:
        raise ValueError("Duplicate package")
    return sorted(result,key=lambda p:p["credits"])

def audit(snapshot,web_packages,providers):
    bot_packages=validated_packages(snapshot["packages"])
    web_packages=validated_packages(web_packages)
    references=snapshot["retail_references"]
    if not isinstance(references,dict) or any(v is not None and (type(v) is not int or not 0<v<=1000000) for v in references.values()):
        raise ValueError("Invalid retail references")
    comparisons=[]
    # These are scenario references, not claims of identical provider/model/quality.
    # Quotes are obtained locally; estimate_cost has no provider side effects.
    video=providers.get("comet_video")
    enabled_models=getattr(video,"model_allowlist",())
    seedance_id=next((m for m in ("seedance-2-5-260628","seedance-2-5","seedance-2.5") if m in enabled_models),None)
    specs=[("openai_image_medium","image","image",{"prompt":"pricing audit"}),
           ("selfie","selfie","selfie",{"prompt":"pricing audit"}),
           ("suno","audio","audio",{"prompt":"pricing audit","preset":"custom"}),
           ("seedance:default:4","comet_video","video",{"model_id":"comet:"+seedance_id if seedance_id else "","seconds":4}),
           ("seedance:default:8","comet_video","video",{"model_id":"comet:"+seedance_id if seedance_id else "","seconds":8}),
           ("seedance:default:15","comet_video","video",{"model_id":"comet:"+seedance_id if seedance_id else "","seconds":15})]
    for ref,key,kind,payload in specs:
        provider=providers.get(key)
        amount=None
        if provider and getattr(provider,"available",True) and (key!="comet_video" or seedance_id is not None):
            try:
                price=provider.estimate_cost(ProviderRequest(kind=kind,payload=payload)).credits
                if type(price) is int and price>=0:
                    amount=price
            except (ValueError,TypeError,KeyError,AttributeError):
                pass
        remote=references.get(ref)
        comparisons.append({"reference":ref,"telegram_credits":remote,"web_credits":amount,
            "comparison":"unavailable" if amount is None or remote is None else "same_number" if amount==remote else "different",
            "equivalent_service_verified":False,**({"web_model":seedance_id} if key=="comet_video" else {})})
    return {"connected":True,"topup_packages_match":bot_packages==web_packages,"telegram_packages":bot_packages,
            "web_packages":web_packages,"telegram_credit_scale_v1":snapshot.get("credit_scale_v1") is True,
            "references":comparisons,"paid_cutover_ready":False,"read_only":True}
