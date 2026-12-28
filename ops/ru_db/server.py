"""База Доктора Пульса на сервере в России. Хранит зашифрованные записи; ключ приходит от бота и живёт только в памяти."""
import hashlib, hmac, json, os, sqlite3, ssl, sys, threading, time
from collections import OrderedDict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
sys.path.insert(0, os.environ.get("CODE", str(Path(__file__).parent)))
from store import NoCredits, Store
from wire import METHODS, WRITE, digest, pack, unpack

DATA = Path(os.environ.get("DATA", "/var/lib/doctor-db")); DB = DATA / "doctor.db"; MARK = DATA / "key.check"; BACK = DATA / "backup"
TOKEN = os.environ["TOKEN"]; LIMIT = 90_000_000
st = {"db": None}; lock = threading.RLock(); done: "OrderedDict[str, list]" = OrderedDict(); fails: dict = {}

def mark(key, salt): return hashlib.scrypt(key.encode(), salt=salt, n=2 ** 14, r=8, p=1).hex()
def empty():
    if not DB.exists(): return True
    c = sqlite3.connect(DB)
    try: return not c.execute("SELECT name FROM sqlite_master WHERE name='users'").fetchone()
    finally: c.close()
def unlock(key):
    if not key: return {"ok": False}
    with lock:
        if MARK.exists():
            salt, want = MARK.read_text().split(":")
            if not hmac.compare_digest(mark(key, bytes.fromhex(salt)), want): return {"ok": False}
        else:
            salt = os.urandom(16); MARK.write_text(salt.hex() + ":" + mark(key, salt)); MARK.chmod(0o600)
        e = empty(); st["key"] = key
        if not e and st["db"] is None: st["db"] = Store(DB, key)
        return {"ok": True, "empty": e}
def snapshot(dst):
    a, b = sqlite3.connect(DB), sqlite3.connect(dst)
    try: a.backup(b)
    finally: a.close(); b.close()
    os.chmod(dst, 0o600)
def once(i, f):
    """Повтор с тем же номером получает прежний ответ и не выполняется второй раз."""
    with lock:
        while done and next(iter(done.values()))[2] < time.time() - 300: done.popitem(last=False)
        if i in done: slot = done[i]; mine = False
        else:
            slot = done[i] = [threading.Event(), None, time.time()]; mine = True
    if not mine: slot[0].wait(60); return slot[1] or {"err": "busy"}
    try: slot[1] = safe(f)
    finally: slot[0].set()
    return slot[1]
def safe(f):
    try: return f()
    except NoCredits: return {"err": "NoCredits"}
    except Exception as e: print("rpc error:", type(e).__name__, flush=True); return {"err": type(e).__name__}

class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"; timeout = 120; server_version = "db"; sys_version = ""
    def log_message(self, *a): pass
    def out(self, code, body=b"", kind="application/json"):
        if isinstance(body, dict): body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code); self.send_header("Content-Type", kind); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def do_GET(self): self.close_connection = True; self.out(404)
    def do_POST(self):
        ip, now = self.client_address[0], time.time(); bad = [t for t in fails.get(ip, []) if t > now - 600]
        if len(bad) > 20 or not hmac.compare_digest(self.headers.get("Authorization", "").encode(), ("Bearer " + TOKEN).encode()):
            if len(fails) > 5000: fails.clear()
            fails[ip] = bad + [now]; self.close_connection = True; self.out(401); return
        try: n = int(self.headers.get("Content-Length", ""))
        except ValueError: self.close_connection = True; self.out(400); return
        if not 0 <= n <= (2_000_000_000 if self.path == "/import" else LIMIT): self.close_connection = True; self.out(413); return
        if self.path == "/import":
            with lock:
                if not empty(): self.close_connection = True; self.out(409); return          # готовую базу поверх не затираем
                tmp = DATA / "incoming.db"
                with open(tmp, "wb") as f:
                    while n > 0:
                        b = self.rfile.read(min(n, 1 << 20))
                        if not b: break
                        f.write(b); n -= len(b)
                try: d = digest(tmp)
                except Exception: tmp.unlink(missing_ok=True); self.out(400); return
                os.chmod(tmp, 0o600)
                for x in ("-wal", "-shm"): Path(str(DB) + x).unlink(missing_ok=True)
                os.replace(tmp, DB); BACK.mkdir(exist_ok=True); snapshot(BACK / "first.db"); self.out(200, {"digest": d}); return
        body = self.rfile.read(n)
        try: x = json.loads(body)
        except ValueError: self.out(400); return
        if self.path == "/unlock": self.out(200, unlock(str(x.get("key") or "")))
        elif self.path == "/create":
            with lock:
                if st.get("key") and st["db"] is None: st["db"] = Store(DB, st["key"])
            self.out(200, {"ok": True})
        elif self.path == "/export":
            tmp = DATA / "outgoing.db"
            with lock: tmp.unlink(missing_ok=True); snapshot(tmp); b = tmp.read_bytes(); tmp.unlink()
            self.out(200, b, "application/octet-stream")
        elif self.path == "/rpc":
            if x.get("m") not in METHODS or not x.get("id"): self.out(400); return
            if st["db"] is None: self.out(200, {"locked": True}); return
            run = lambda: {"ok": pack(getattr(st["db"], x["m"])(*unpack(x["a"]), **unpack(x["k"])))}
            self.out(200, once(str(x["id"]), run) if x["m"] in WRITE else safe(run))
        else: self.out(404)

def backups():
    while True:
        try:
            if not empty():
                BACK.mkdir(exist_ok=True); f = BACK / time.strftime("day-%Y%m%d.db")
                if not f.exists(): snapshot(f)
                for old in sorted(BACK.glob("day-*.db"))[:-7]: old.unlink()
                if (BACK / "first.db").exists() and time.time() - (BACK / "first.db").stat().st_mtime > 7 * 86400: (BACK / "first.db").unlink()
        except Exception as e: print("backup error:", type(e).__name__, flush=True)
        time.sleep(3600)

def main():
    os.umask(0o077); DATA.mkdir(parents=True, exist_ok=True); s = ThreadingHTTPServer(("", int(os.environ.get("PORT", "8443"))), H); s.daemon_threads = True
    c = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); c.minimum_version = ssl.TLSVersion.TLSv1_3; c.load_cert_chain(os.environ["CERT"], os.environ["KEYFILE"])
    s.socket = c.wrap_socket(s.socket, server_side=True, do_handshake_on_connect=False)      # медленное рукопожатие не держит остальных
    threading.Thread(target=backups, daemon=True).start(); print("db ready", flush=True); s.serve_forever()
if __name__ == "__main__": main()
