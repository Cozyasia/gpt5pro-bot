"""Shared Telegram ledger protocol. Disabled for live mutations until cutover audit."""
import hmac
import json
import math
import os
import re
import sqlite3
import time
from pathlib import Path
import tornado.web
from .web_entitlements import bridge_mac
from .web_pilot_access import support_test, pilot_allowed

FEATURE="web_generation"
MAX_CREDITS=100000

def transact(db_path,op,user_id,job,credits,to_usd,unlimited=False):
    if op not in {"reserve","capture","release","status"} or type(user_id) is not int or not 0<user_id<2**63 or type(credits) is not int or not 0<=credits<=MAX_CREDITS or not isinstance(job,str) or not re.fullmatch(r"[a-f0-9]{32}",job):
        raise ValueError("Invalid terms")
    tx="web-"+job
    with sqlite3.connect(Path(db_path).resolve().as_uri()+"?mode=rw",uri=True,timeout=15) as conn:
        conn.execute("BEGIN IMMEDIATE")
        row=conn.execute("SELECT user_id,feature,credits,retail_usd,status FROM credit_ledger WHERE tx_id=?",(tx,)).fetchone()
        if row and (row[0]!=user_id or row[1]!=FEATURE or row[2]!=credits):
            return {"ok":True,"state":"conflict"}
        if op=="status":
            return {"ok":True,"state":row[4] if row else "missing"}
        if op=="reserve":
            if row:
                return {"ok":True,"state":row[4]}
            if (credits==0)!=bool(unlimited):
                return {"ok":True,"state":"entitlement_conflict"}
            retail=float(to_usd(credits))
            if not math.isfinite(retail) or retail<0 or (credits>0 and retail<=0) or (credits==0 and retail!=0):
                raise ValueError("Invalid scale")
            total=conn.execute("SELECT COALESCE(usd,0) FROM wallet WHERE user_id=?",(user_id,)).fetchone()
            balance=float(total[0] if total else 0)
            held=float(conn.execute("SELECT COALESCE(SUM(retail_usd),0) FROM credit_ledger WHERE user_id=? AND status='reserved'",(user_id,)).fetchone()[0])
            if not math.isfinite(balance) or not math.isfinite(held) or held<0:
                raise ValueError("Invalid wallet")
            if credits and balance-held+1e-9<retail:
                return {"ok":True,"state":"insufficient"}
            now=int(time.time())
            conn.execute("INSERT INTO credit_ledger(tx_id,user_id,feature,engine,provider_cost_usd,retail_usd,credits,status,metadata_json,created_ts,updated_ts) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                         (tx,user_id,FEATURE,"web",0,retail,credits,"reserved","{}",now,now))
            return {"ok":True,"state":"reserved"}
        if not row:
            return {"ok":True,"state":"missing"}
        if row[4]!="reserved":
            return {"ok":True,"state":row[4]}
        if op=="release":
            conn.execute("UPDATE credit_ledger SET status='released',updated_ts=? WHERE tx_id=?",(int(time.time()),tx))
            return {"ok":True,"state":"released"}
        retail=float(row[3])
        if not math.isfinite(retail) or retail<0:
            raise ValueError("Invalid reservation")
        if retail:
            changed=conn.execute("UPDATE wallet SET usd=COALESCE(usd,0)-? WHERE user_id=? AND COALESCE(usd,0)+1e-9>=?",(retail,user_id,retail)).rowcount
            if changed!=1:
                return {"ok":True,"state":"insufficient_at_capture"}
        conn.execute("UPDATE credit_ledger SET status='charged',updated_ts=? WHERE tx_id=?",(int(time.time()),tx))
        return {"ok":True,"state":"charged"}

def debit_available(db_path,user_id,usd,release_stale=lambda cur,uid:None):
    amount=float(usd)
    if type(user_id) is not int or user_id<=0 or not math.isfinite(amount) or amount<0:
        return False
    with sqlite3.connect(Path(db_path).resolve().as_uri()+"?mode=rw",uri=True,timeout=30) as conn:
        conn.execute("BEGIN IMMEDIATE")
        cur=conn.cursor()
        release_stale(cur,user_id)
        cur.execute("INSERT OR IGNORE INTO wallet(user_id) VALUES (?)",(user_id,))
        cur.execute("UPDATE wallet SET usd=COALESCE(usd,0)-? WHERE user_id=? AND COALESCE(usd,0)+1e-9 >= ? + (SELECT COALESCE(SUM(retail_usd),0) FROM credit_ledger WHERE user_id=? AND status='reserved')",
                    (amount,user_id,amount,user_id))
        return cur.rowcount==1

def enabled():
    return os.getenv("WEB_SHARED_WALLET_WRITE_ENABLED","")=="1"

def owner_pilot():
    return os.getenv("WEB_SHARED_WALLET_OWNER_PILOT","1")=="1"

def make_handler(token,db_path,to_usd,is_unlimited,owner_id):
    class Handler(tornado.web.RequestHandler):
        def set_default_headers(self):
            self.set_header("Cache-Control","private, no-store")
            self.set_header("Content-Type","application/json")
        def post(self):
            stamp=self.request.headers.get("X-Neyronix-Timestamp","")
            nonce=self.request.headers.get("X-Neyronix-Nonce","")
            sig=self.request.headers.get("X-Neyronix-Signature","")
            body=self.request.body
            if not (token and len(body)<=512 and re.fullmatch(r"[0-9]{10}",stamp) and abs(time.time()-int(stamp))<=60
                    and re.fullmatch(r"[a-f0-9]{32}",nonce) and hmac.compare_digest(sig,bridge_mac(token,"wallet-tx-request",stamp,nonce,body))):
                raise tornado.web.HTTPError(403)
            try:
                payload=json.loads(body)
                if payload=={"op":"health"}:
                    result={"ok":True,"version":1,"writes_enabled":enabled(),"owner_pilot":bool(owner_id and owner_pilot()),"welcome_import_supported":True,"welcome_import_enabled":enabled(),"welcome_onboarding_supported":True}
                elif set(payload)=={"op","telegram_user_id","job","credits"}:
                    op=payload["op"]
                    uid=payload["telegram_user_id"]
                    if type(uid) is not int or not 0<uid<2**63:
                        raise ValueError("Invalid user")
                    pilot=bool(pilot_allowed(uid,owner_id) and type(payload["credits"]) is int and payload["credits"]==0 and owner_pilot())
                    if op in {"welcome-status","welcome-import"}:
                        from .welcome_transfer import receive
                        # Restrict the initial migration to the verified owner.
                        # No credit can be imported while the paid gate is off.
                        if uid!=owner_id or not owner_id or not enabled():
                            result={"ok":True,"state":"disabled"}
                        else:
                            result=receive(db_path,op,uid,payload["job"],payload["credits"],to_usd)
                    elif op in {"welcome-onboarding-status","welcome-onboarding-import"}:
                        from .welcome_transfer import receive
                        if type(payload["credits"]) is not int or payload["credits"]!=100:
                            raise ValueError("Invalid onboarding grant")
                        # Same unique Telegram identity and receipt table as legacy import.
                        # Only signed server requests, never a public user callback.
                        if not enabled() and op=="welcome-onboarding-import":
                            result={"ok":True,"state":"disabled"}
                        else:
                            result=receive(db_path,"welcome-status" if op.endswith("status") else "welcome-import",uid,payload["job"],100,to_usd)
                    elif op=="reserve" and not enabled() and not pilot:
                        result={"ok":True,"state":"disabled"}
                    else:
                        result=transact(db_path,op,uid,payload["job"],payload["credits"],to_usd,(is_unlimited(uid,None) or support_test(uid)) if op=="reserve" else False)
                else:
                    raise ValueError("Invalid payload")
            except (ValueError,TypeError,KeyError,sqlite3.Error):
                raise tornado.web.HTTPError(503)
            raw=json.dumps(result,separators=(",",":")).encode()
            self.set_header("X-Neyronix-Signature",bridge_mac(token,"wallet-tx-response",stamp,nonce,raw))
            self.finish(raw)
    return Handler
