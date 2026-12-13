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
    from app.services.unified_tariffs import effective_price, price_for, mode
    comparisons=[]
    # These are scenario references, not claims of identical provider/model/quality.
    # Quotes are obtained locally; estimate_cost has no provider side effects.
    specs=[("openai_image_medium","image","image",{"prompt":"pricing audit"}),
           ("selfie","selfie","selfie",{"prompt":"pricing audit"}),
           ("suno","audio","audio",{"prompt":"pricing audit","preset":"custom"}),
           ("seedance:default:4","comet_video","video",{"model_id":"comet:seedance-2-5","seconds":4}),
           ("seedance:default:8","comet_video","video",{"model_id":"comet:seedance-2-5","seconds":8}),
           ("seedance:default:15","comet_video","video",{"model_id":"comet:seedance-2-5","seconds":15})]
    for ref,key,kind,payload in specs:
        provider=providers.get(key)
        amount=None
        if provider and getattr(provider,"available",True):
            try:
                price=provider.estimate_cost(ProviderRequest(kind=kind,payload=payload)).credits
                if type(price) is int and price>=0:
                    amount=price
            except (ValueError,TypeError,KeyError,AttributeError):
                pass
        legacy_amount=amount
        candidate=None
        if provider and amount is not None:
            try:
                candidate=price_for(provider,kind,payload)
            except (ValueError,TypeError,KeyError,AttributeError,ArithmeticError,RuntimeError):
                pass
            try:
                amount=effective_price(provider,kind,payload,amount)
            except (ValueError,TypeError,KeyError,AttributeError,ArithmeticError,RuntimeError):
                amount=None
        remote=references.get(ref)
        comparisons.append({"reference":ref,"telegram_credits":remote,"web_credits":amount,
            "legacy_web_credits":legacy_amount,"unified_candidate_credits":candidate,
            "comparison":"unavailable" if amount is None or remote is None else "same_number" if amount==remote else "different",
            "equivalent_service_verified":False})
    video_quotes=[item["web_credits"] for item in comparisons if item["reference"].startswith("seedance:")]
    video_quotes_increase_with_duration=len(video_quotes)==3 and all(type(v) is int and v>0 for v in video_quotes) and video_quotes[0]<video_quotes[1]<video_quotes[2]
    return {"connected":True,"topup_packages_match":bot_packages==web_packages,"telegram_packages":bot_packages,
            "web_packages":web_packages,"telegram_credit_scale_v1":snapshot.get("credit_scale_v1") is True,
            "references":comparisons,"tariff_mode":mode(),"video_quotes_increase_with_duration":video_quotes_increase_with_duration,"paid_cutover_ready":False,"read_only":True}
