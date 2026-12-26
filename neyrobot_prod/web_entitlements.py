"""Read-only, authenticated entitlement lookup for the NEYRONIX Web API."""
import hashlib
import hmac
import json
import re
import time

import tornado.web
from .web_pilot_access import support_test, pilot_allowed


def bridge_mac(token, direction, timestamp, nonce, body):
    key=hmac.new(token.encode(),b"neyronix-entitlement-v1",hashlib.sha256).digest()
    message=direction.encode()+b"."+timestamp.encode()+b"."+nonce.encode()+b"."+body
    return hmac.new(key,message,hashlib.sha256).hexdigest()


def make_handler(token, is_unlimited, owner_id=0):
    class EntitlementHandler(tornado.web.RequestHandler):
        def set_default_headers(self):
            self.set_header("Cache-Control","no-store")
            self.set_header("Content-Type","application/json")
        async def post(self):
            body=self.request.body
            stamp=self.request.headers.get("X-Neyronix-Timestamp","")
            nonce=self.request.headers.get("X-Neyronix-Nonce","")
            sig=self.request.headers.get("X-Neyronix-Signature","")
            try:
                valid=(bool(token) and len(body)<=256 and bool(re.fullmatch(r"[0-9]{10}",stamp))
                       and abs(time.time()-int(stamp))<=60 and bool(re.fullmatch(r"[a-f0-9]{32}",nonce))
                       and len(sig)==64 and hmac.compare_digest(sig,bridge_mac(token,"request",stamp,nonce,body)))
            except (ValueError,TypeError):
                valid=False
            if not valid:
                self.set_status(403); self.finish({"ok":False}); return
            try:
                request=json.loads(body)
                if request=={"op":"health"}:
                    response={"ok":True,"version":1,"owner_scope":bool(owner_id),"owner_pilot_ready":bool(owner_id and is_unlimited(owner_id,None))}
                elif set(request)=={"telegram_user_id"} and type(request["telegram_user_id"]) is int and 0<request["telegram_user_id"]<2**63:
                    # Only immutable IDs; do not grant rights from a stale or recycled username.
                    response={"ok":True,"unlimited":bool(is_unlimited(request["telegram_user_id"],None) or support_test(request["telegram_user_id"])),
                              "pilot":pilot_allowed(request["telegram_user_id"],owner_id),
                              "owner":bool(owner_id and request["telegram_user_id"]==owner_id)}
                else:
                    raise ValueError()
            except (ValueError,TypeError,KeyError):
                self.set_status(400); self.finish({"ok":False}); return
            data=json.dumps(response,separators=(",",":")).encode()
            self.set_header("X-Neyronix-Signature",bridge_mac(token,"response",stamp,nonce,data))
            self.finish(data)
    return EntitlementHandler
