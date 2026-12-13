"""Manual, non-destructive SQLite cutover using the existing signed media store.

Run backup in the OLD live service shell after blocking traffic and draining jobs.
Run restore in the NEW service with its permanent disk mounted. Never overwrite a DB.
The encrypted snapshot contains no plaintext in the remote media namespace.
"""
import argparse
import hashlib
import json
import os
import re
import sqlite3
import tempfile
import time
from pathlib import Path
from sqlalchemy.engine import make_url
from app.services.durable_media import root, store, ensure_local, enabled

def cipher():
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    from cryptography.hazmat.primitives import hashes
    secret=os.environ["SESSION_SECRET"].encode()
    if len(secret)<32:
        raise RuntimeError("SESSION_SECRET too short")
    key=HKDF(algorithm=hashes.SHA256(),length=32,salt=b"neyronix-web-db-backup-v1",info=b"sqlite-snapshot").derive(secret)
    return AESGCM(key)

MAGIC=b"NXSQL1"
TABLES=("users","credit_accounts","account_identities","generation_tasks","credit_reservations","credit_ledger","billing_payment_receipts","assets","projects","conversations","chat_messages","medical_profiles","medical_records","telegram_auth_assertions","telegram_login_nonces")

def database_path():
    url=make_url(os.environ["DATABASE_URL"])
    if url.get_backend_name()!="sqlite" or not url.database or url.database==":memory:":
        raise RuntimeError("Expected existing on-disk SQLite database")
    return Path(url.database).resolve()

def inspect(path):
    if not path.is_file():
        raise RuntimeError("Existing database file not found")
    with sqlite3.connect(path.as_uri()+"?mode=ro",uri=True,timeout=10) as db:
        if db.execute("PRAGMA integrity_check").fetchall()!=[("ok",)]:
            raise RuntimeError("Database integrity check failed")
        names={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        counts={t:db.execute(f'SELECT count(*) FROM "{t}"').fetchone()[0] for t in TABLES if t in names}
        if "users" not in names or "generation_tasks" not in names:
            raise RuntimeError("Unexpected database schema")
        active=db.execute("SELECT count(*) FROM generation_tasks WHERE upper(state) IN ('QUEUED','RUNNING','ASSEMBLING','PARTIAL_SUCCESS')").fetchone()[0]
        return {"counts":counts,"active_tasks":active}

def backup():
    if not enabled():
        raise RuntimeError("Persistent media storage is disabled")
    source=database_path()
    report=inspect(source)
    if report["active_tasks"]:
        raise RuntimeError("Active generations remain; drain before cutover")
    if os.getenv("WEB_DB_CUTOVER_CONFIRMED")!="1":
        raise RuntimeError("Confirm that writes and traffic are paused using WEB_DB_CUTOVER_CONFIRMED=1")
    with tempfile.TemporaryDirectory() as tmp:
        snapshot=Path(tmp)/"snapshot.sqlite"
        with sqlite3.connect(source.as_uri()+"?mode=ro",uri=True,timeout=10) as live:
            with sqlite3.connect(snapshot) as destination:
                live.backup(destination)
        check=inspect(snapshot)
        if check!=report or inspect(source)!=report:
            raise RuntimeError("Database changed during snapshot; block traffic and retry")
        if snapshot.stat().st_size>55_000_000:
            raise RuntimeError("Snapshot exceeds store limit; use a larger dedicated backup destination")
        plain=snapshot.read_bytes()
        nonce=os.urandom(12)
        data=MAGIC+nonce+cipher().encrypt(nonce,plain,MAGIC)
        name=f"db-backup-{int(time.time())}-{hashlib.sha256(data).hexdigest()[:20]}.bin"
        path=root()/"generated"/"0"/name
        path.parent.mkdir(parents=True,exist_ok=True)
        try:
            path.write_bytes(data)
            path.chmod(0o600)
            store(path,0)
            path.unlink()
            if not ensure_local(path,0) or path.read_bytes()!=data:
                raise RuntimeError("Backup readback failed")
            print(json.dumps({"backup":name,"verified":True,**check},ensure_ascii=False))
        finally:
            path.unlink(missing_ok=True)

def restore(name,target):
    if not enabled() or not re.fullmatch(r"db-backup-[0-9]{10}-[a-f0-9]{20}\.bin",name):
        raise RuntimeError("Invalid backup reference")
    target=Path(target).resolve()
    mount=Path("/data")
    if not mount.is_mount() or not target.is_relative_to(mount) or target.suffix not in {".db",".sqlite"}:
        raise RuntimeError("Restore requires mounted /data and a dedicated SQLite path")
    if target.exists() or any(Path(str(target)+suffix).exists() for suffix in ("-wal","-shm","-journal")):
        raise RuntimeError("Refusing to overwrite an existing database or journal")
    path=root()/"generated"/"0"/name
    path.unlink(missing_ok=True)
    if not ensure_local(path,0):
        raise RuntimeError("Encrypted snapshot unavailable")
    temporary=None
    try:
        data=path.read_bytes()
        if not data.startswith(MAGIC) or hashlib.sha256(data).hexdigest()[:20]!=name.split("-")[-1].split(".")[0]:
            raise RuntimeError("Snapshot identity mismatch")
        plain=cipher().decrypt(data[len(MAGIC):len(MAGIC)+12],data[len(MAGIC)+12:],MAGIC)
        target.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
        fd,temp=tempfile.mkstemp(prefix=".restore-db-",dir=target.parent)
        temporary=Path(temp)
        with os.fdopen(fd,"wb") as file:
            file.write(plain)
            file.flush()
            os.fsync(file.fileno())
        report=inspect(temporary)
        if report["active_tasks"]:
            raise RuntimeError("Backup has unresolved active tasks")
        os.link(temporary,target) # atomic, fails if target already exists
        fd=os.open(target.parent,os.O_RDONLY)
        try: os.fsync(fd)
        finally: os.close(fd)
        print(json.dumps({"restored":True,**report},ensure_ascii=False))
    finally:
        path.unlink(missing_ok=True)
        if temporary is not None:
            temporary.unlink(missing_ok=True)

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("action",choices=("audit","backup","restore"))
    parser.add_argument("--key")
    parser.add_argument("--target")
    args=parser.parse_args()
    if args.action=="audit":
        print(json.dumps(inspect(database_path()),ensure_ascii=False))
    elif args.action=="backup":
        backup()
    elif not args.key or not args.target:
        parser.error("restore requires --key and --target")
    else:
        restore(args.key,args.target)
