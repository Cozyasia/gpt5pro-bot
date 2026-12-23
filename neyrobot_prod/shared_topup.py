"""Immutable payment destination and atomic shared-wallet delivery.

Legacy invoices (without a routing record) must always use the old Web bridge.
Only new invoices registered in shared mode are routed to Telegram's wallet.
"""
import math
import sqlite3
import time
from pathlib import Path

from neyronix_pricing import credit_packages_rub as _credit_packages_rub

PACKAGES = _credit_packages_rub()

def ensure_schema(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS web_topup_routes(
        payment_id TEXT PRIMARY KEY, destination TEXT NOT NULL CHECK(destination IN ('web','shared'))
    )""")
    conn.execute("""CREATE TABLE IF NOT EXISTS web_shared_topup_receipts(
        payment_id TEXT PRIMARY KEY, user_id INTEGER NOT NULL, credits INTEGER NOT NULL,
        amount_rub INTEGER NOT NULL, credited_usd REAL NOT NULL, created_ts INTEGER NOT NULL
    )""")

def register_route(conn,payment_id,shared):
    ensure_schema(conn)
    conn.execute("INSERT OR IGNORE INTO web_topup_routes VALUES (?,?)",(payment_id,"shared" if shared else "web"))

def destination(db_path,payment_id):
    with sqlite3.connect(Path(db_path).resolve().as_uri()+"?mode=ro",uri=True,timeout=10) as conn:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='web_topup_routes'").fetchone():
            return "web"
        row=conn.execute("SELECT destination FROM web_topup_routes WHERE payment_id=?",(payment_id,)).fetchone()
        return row[0] if row else "web"

def deliver(db_path,payment_id,to_usd):
    with sqlite3.connect(Path(db_path).resolve().as_uri()+"?mode=rw",uri=True,timeout=15) as conn:
        conn.execute("BEGIN IMMEDIATE")
        ensure_schema(conn)
        route=conn.execute("SELECT destination FROM web_topup_routes WHERE payment_id=?",(payment_id,)).fetchone()
        if route!=("shared",):
            raise ValueError("Not a shared invoice")
        row=conn.execute("SELECT provider,user_id,credits,amount_rub,status FROM marketplace_topup_outbox WHERE payment_id=?",(payment_id,)).fetchone()
        if not row:
            raise ValueError("Unknown invoice")
        provider,uid,credits,rub,status=row
        if provider!="yookassa" or type(uid) is not int or uid<=0 or PACKAGES.get(credits)!=rub:
            raise ValueError("Invalid invoice terms")
        old=conn.execute("SELECT user_id,credits,amount_rub,credited_usd FROM web_shared_topup_receipts WHERE payment_id=?",(payment_id,)).fetchone()
        if old is not None:
            if old!=(uid,credits,rub,credits/100) or status!="delivered":
                raise ValueError("Conflicting receipt")
            return False
        if status!="paid_pending_delivery":
            raise ValueError("Payment not confirmed or already delivered")
        if conn.execute("SELECT 1 FROM payment_events WHERE provider=? AND (payment_id=? OR provider_charge_id=?)",(provider,payment_id,payment_id)).fetchone():
            raise ValueError("Payment already processed through another route")
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='neyronix_confirmed_topups'").fetchone() and conn.execute("SELECT 1 FROM neyronix_confirmed_topups WHERE provider=? AND payment_id=?",(provider,payment_id)).fetchone():
            raise ValueError("Conflicting legacy topup receipt")
        amount=float(to_usd(credits))
        if not math.isfinite(amount) or abs(amount-credits/100)>1e-8:
            raise ValueError("Canonical credit conversion required")
        conn.execute("INSERT OR IGNORE INTO wallet(user_id) VALUES (?)",(uid,))
        total=conn.execute("SELECT COALESCE(usd,0) FROM wallet WHERE user_id=?",(uid,)).fetchone()[0]
        if not math.isfinite(total) or total<0:
            raise ValueError("Invalid wallet")
        now=int(time.time())
        conn.execute("UPDATE wallet SET usd=COALESCE(usd,0)+? WHERE user_id=?",(amount,uid))
        conn.execute("INSERT INTO web_shared_topup_receipts VALUES (?,?,?,?,?,?)",(payment_id,uid,credits,rub,amount,now))
        conn.execute("UPDATE marketplace_topup_outbox SET status='delivered',attempts=attempts+1,last_error=NULL,delivered_ts=?,updated_ts=? WHERE payment_id=?",(now,now,payment_id))
        return True
