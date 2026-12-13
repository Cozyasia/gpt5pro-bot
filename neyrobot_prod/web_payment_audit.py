"""Read-only preflight of legacy Telegram and WebApp payment delivery.

Only aggregate counters and a keyed digest of delivered receipts leave SQLite.
No payment/customer identifiers or balance values for individual users are logged.
"""
import hashlib
import hmac
import json
import re
import sqlite3
import time
from pathlib import Path
import tornado.web
from .web_entitlements import bridge_mac

def receipt_digest(token, rows):
    key=hmac.new(token.encode(),b"neyronix-payment-reconcile-v1",hashlib.sha256).digest()
    entries=sorted(hmac.new(key,json.dumps(list(row),ensure_ascii=False,separators=(",",":")).encode(),hashlib.sha256).hexdigest() for row in rows)
    return hashlib.sha256("\n".join(entries).encode()).hexdigest()

def inspect_payments(db_path,token):
    with sqlite3.connect(Path(db_path).resolve().as_uri()+"?mode=ro",uri=True,timeout=10) as conn:
        conn.execute("BEGIN")
        counts=dict(conn.execute("SELECT status,COUNT(*) FROM marketplace_topup_outbox GROUP BY status"))
        has_routes=conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='web_topup_routes'").fetchone()
        delivered=list(conn.execute("SELECT provider,payment_id,user_id,credits,amount_rub*100,'RUB' FROM marketplace_topup_outbox WHERE status='delivered'" +
            (" AND NOT EXISTS(SELECT 1 FROM web_topup_routes r WHERE r.payment_id=marketplace_topup_outbox.payment_id AND r.destination='shared')" if has_routes else "")))
        shared_delivered=0
        shared_invalid=0
        if has_routes:
            shared_delivered=conn.execute("SELECT COUNT(*) FROM marketplace_topup_outbox o JOIN web_topup_routes r USING(payment_id) WHERE o.status='delivered' AND r.destination='shared'").fetchone()[0]
            shared_invalid=conn.execute("""SELECT COUNT(*) FROM marketplace_topup_outbox o JOIN web_topup_routes r USING(payment_id)
                LEFT JOIN web_shared_topup_receipts p USING(payment_id) WHERE r.destination='shared' AND o.status='delivered'
                AND (p.payment_id IS NULL OR p.user_id!=o.user_id OR p.credits!=o.credits OR p.amount_rub!=o.amount_rub OR ABS(p.credited_usd-o.credits/100.0)>0.00000001)""").fetchone()[0]
            shared_invalid+=conn.execute("""SELECT COUNT(*) FROM web_shared_topup_receipts p LEFT JOIN marketplace_topup_outbox o USING(payment_id)
                LEFT JOIN web_topup_routes r USING(payment_id) WHERE o.payment_id IS NULL OR o.status!='delivered' OR r.destination IS NULL OR r.destination!='shared'""").fetchone()[0]
        overlap=conn.execute("SELECT COUNT(*) FROM marketplace_topup_outbox o WHERE EXISTS (SELECT 1 FROM payment_events p WHERE p.provider=o.provider AND (p.payment_id=o.payment_id OR p.provider_charge_id=o.payment_id) AND p.status='processed')").fetchone()[0]
        processed=dict(conn.execute("SELECT kind,COUNT(*) FROM payment_events WHERE status='processed' GROUP BY kind"))
        held=conn.execute("SELECT COUNT(*) FROM credit_ledger WHERE status='reserved' AND retail_usd>0").fetchone()[0]
        return {"ok":True,"version":1,"outbox":{"delivered":counts.get("delivered",0)-shared_delivered,"paid_pending_delivery":counts.get("paid_pending_delivery",0),"awaiting_payment":counts.get("awaiting_payment",0),"failed":counts.get("failed",0),"other":sum(v for k,v in counts.items() if k not in {"delivered","paid_pending_delivery","awaiting_payment","failed"})},"overlap_processed":int(overlap)+shared_invalid,"shared_delivered":shared_delivered,"shared_invalid":shared_invalid,"telegram_processed":{"credit_topup":processed.get("credit_topup",0),"wallet_usd":processed.get("wallet_usd",0),"subscription":processed.get("subscription",0)},"paid_reservations":int(held),"delivered_digest":receipt_digest(token,delivered)}

def make_handler(token,db_path):
    class Handler(tornado.web.RequestHandler):
        def set_default_headers(self):
            self.set_header("Cache-Control","private, no-store")
            self.set_header("Content-Type","application/json")
        def post(self):
            stamp=self.request.headers.get("X-Neyronix-Timestamp","")
            nonce=self.request.headers.get("X-Neyronix-Nonce","")
            sig=self.request.headers.get("X-Neyronix-Signature","")
            body=self.request.body
            if not (token and len(body)<=128 and re.fullmatch(r"[0-9]{10}",stamp) and abs(time.time()-int(stamp))<=60 and re.fullmatch(r"[a-f0-9]{32}",nonce) and hmac.compare_digest(sig,bridge_mac(token,"payment-audit-request",stamp,nonce,body))):
                raise tornado.web.HTTPError(403)
            try:
                if json.loads(body)!={"op":"audit"}:
                    raise ValueError()
                result=inspect_payments(db_path,token)
            except (ValueError,TypeError,sqlite3.Error):
                raise tornado.web.HTTPError(503)
            raw=json.dumps(result,separators=(",",":")).encode()
            self.set_header("X-Neyronix-Signature",bridge_mac(token,"payment-audit-response",stamp,nonce,raw))
            self.finish(raw)
    return Handler
