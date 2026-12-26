"""Read-only, authenticated wallet audit. Never changes the Telegram wallet."""
import hashlib
import hmac
import json
import math
import re
import sqlite3
import time
from pathlib import Path
import tornado.web
from .web_entitlements import bridge_mac

def audit(db_path, user_id, usd_to_credits):
    path=Path(db_path).resolve()
    with sqlite3.connect(path.as_uri()+"?mode=ro",uri=True,timeout=5) as conn:
        conn.execute("BEGIN")
        row=conn.execute("SELECT COALESCE(usd,0) FROM wallet WHERE user_id=?",(user_id,)).fetchone()
        total=float(row[0] if row else 0)
        reserved=float(conn.execute("SELECT COALESCE(SUM(retail_usd),0) FROM credit_ledger WHERE user_id=? AND status='reserved'",(user_id,)).fetchone()[0])
        if not math.isfinite(total) or not math.isfinite(reserved) or total<0 or reserved<0:
            raise ValueError("Invalid wallet")
        conversion=float(usd_to_credits(1))
        if not math.isfinite(conversion) or conversion<=0:
            raise ValueError("Invalid credit scale")
        return {"ok":True,"version":1,"credits":math.floor(max(0,float(usd_to_credits(max(0,total-reserved))))+1e-8),
                "reserved_credits":round(float(usd_to_credits(reserved)),4),"read_only":True}

def make_handler(token,db_path,usd_to_credits):
    class Handler(tornado.web.RequestHandler):
        def set_default_headers(self):
            self.set_header("Cache-Control","private, no-store")
            self.set_header("Content-Type","application/json")
        def post(self):
            stamp=self.request.headers.get("X-Neyronix-Timestamp","")
            nonce=self.request.headers.get("X-Neyronix-Nonce","")
            sig=self.request.headers.get("X-Neyronix-Signature","")
            body=self.request.body
            if not (token and len(body)<=256 and re.fullmatch(r"[0-9]{10}",stamp) and abs(time.time()-int(stamp))<=60
                    and re.fullmatch(r"[a-f0-9]{32}",nonce) and hmac.compare_digest(sig,bridge_mac(token,"wallet-audit-request",stamp,nonce,body))):
                raise tornado.web.HTTPError(403)
            try:
                payload=json.loads(body)
                if payload=={"op":"health"}:
                    with sqlite3.connect(Path(db_path).resolve().as_uri()+"?mode=ro",uri=True,timeout=5) as conn:
                        conn.execute("SELECT usd FROM wallet LIMIT 0")
                        conn.execute("SELECT retail_usd,status FROM credit_ledger LIMIT 0")
                    result={"ok":True,"version":1,"read_only":True}
                elif set(payload)=={"telegram_user_id"} and type(payload["telegram_user_id"]) is int and 0<payload["telegram_user_id"]<2**63:
                    result=audit(db_path,payload["telegram_user_id"],usd_to_credits)
                else:
                    raise ValueError()
            except (ValueError,TypeError,KeyError,sqlite3.Error):
                raise tornado.web.HTTPError(503)
            raw=json.dumps(result,separators=(",",":")).encode()
            self.set_header("X-Neyronix-Signature",bridge_mac(token,"wallet-audit-response",stamp,nonce,raw))
            self.finish(raw)
    return Handler
