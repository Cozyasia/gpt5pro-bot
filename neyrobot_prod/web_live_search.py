"""Signed live search relay for the verified unlimited account pilot."""
import hmac
import json
import re
import time
import tornado.web
from .web_entitlements import bridge_mac
from .web_pilot_access import support_test, pilot_allowed

def make_handler(token, is_unlimited, owner_id, search, ready):
    class Handler(tornado.web.RequestHandler):
        def set_default_headers(self):
            self.set_header("Cache-Control","private, no-store")
            self.set_header("Content-Type","application/json")
        async def post(self):
            body=self.request.body
            stamp=self.request.headers.get("X-Neyronix-Timestamp","")
            nonce=self.request.headers.get("X-Neyronix-Nonce","")
            sig=self.request.headers.get("X-Neyronix-Signature","")
            if not (token and len(body)<=16000 and re.fullmatch(r"[0-9]{10}",stamp) and abs(time.time()-int(stamp))<=60 and re.fullmatch(r"[a-f0-9]{32}",nonce) and hmac.compare_digest(sig,bridge_mac(token,"live-search-request",stamp,nonce,body))):
                raise tornado.web.HTTPError(403)
            try:
                payload=json.loads(body)
                if payload=={"op":"health"}:
                    result={"ok":True,"version":1,"ready":bool(ready()),"owner_pilot":bool(owner_id and is_unlimited(owner_id,None))}
                else:
                    if set(payload)!={"telegram_user_id","query"}:
                        raise ValueError()
                    uid=payload["telegram_user_id"]
                    query=payload["query"]
                    if not pilot_allowed(uid,owner_id) or not (is_unlimited(uid,None) or support_test(uid)):
                        raise tornado.web.HTTPError(403)
                    if not isinstance(query,str) or not 1<=len(query.strip())<=2000:
                        raise ValueError()
                    if not ready():
                        raise tornado.web.HTTPError(503)
                    sources=await search(query.strip())
                    if not isinstance(sources,str) or not sources.strip() or "URL: https://" not in sources:
                        raise tornado.web.HTTPError(503)
                    result={"ok":True,"sources":sources[:22000],"retrieved_at":int(time.time())}
            except (TypeError,ValueError,KeyError):
                raise tornado.web.HTTPError(400)
            raw=json.dumps(result,ensure_ascii=False,separators=(",",":")).encode()
            self.set_header("X-Neyronix-Signature",bridge_mac(token,"live-search-response",stamp,nonce,raw))
            self.finish(raw)
    return Handler
