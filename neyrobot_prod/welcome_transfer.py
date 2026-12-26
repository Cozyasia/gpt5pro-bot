"""Idempotent receipt of a verified legacy Web welcome grant.
No endpoint or production call is enabled by this module alone.
"""
import math
import re
import sqlite3
import time
from pathlib import Path

def receive(db_path,op,user_id,job,credits,to_usd):
    if op not in {"welcome-status","welcome-import"} or type(user_id) is not int or not 0<user_id<2**63 or type(credits) is not int or not 1<=credits<=100 or not isinstance(job,str) or not re.fullmatch(r"[a-f0-9]{32}",job):
        raise ValueError("Invalid migration terms")
    with sqlite3.connect(Path(db_path).resolve().as_uri()+"?mode=rw",uri=True,timeout=15) as conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("""CREATE TABLE IF NOT EXISTS web_welcome_imports (
            job TEXT PRIMARY KEY, user_id INTEGER NOT NULL UNIQUE,
            credits INTEGER NOT NULL CHECK(credits BETWEEN 1 AND 100),
            usd REAL NOT NULL, created_ts INTEGER NOT NULL)""")
        row=conn.execute("SELECT job,user_id,credits FROM web_welcome_imports WHERE job=? OR user_id=?",(job,user_id)).fetchall()
        if row:
            return {"ok":True,"state":"imported" if row==[(job,user_id,credits)] else "conflict"}
        if op=="welcome-status":
            return {"ok":True,"state":"missing"}
        amount=float(to_usd(credits))
        if not math.isfinite(amount) or abs(amount-credits/100)>1e-8:
            raise ValueError("Canonical scale required")
        conn.execute("INSERT OR IGNORE INTO wallet(user_id) VALUES (?)",(user_id,))
        current=conn.execute("SELECT COALESCE(usd,0) FROM wallet WHERE user_id=?",(user_id,)).fetchone()[0]
        if not math.isfinite(current) or current<0:
            raise ValueError("Invalid wallet")
        conn.execute("UPDATE wallet SET usd=COALESCE(usd,0)+? WHERE user_id=?",(amount,user_id))
        conn.execute("INSERT INTO web_welcome_imports(job,user_id,credits,usd,created_ts) VALUES(?,?,?,?,?)",(job,user_id,credits,amount,int(time.time())))
        return {"ok":True,"state":"imported"}
