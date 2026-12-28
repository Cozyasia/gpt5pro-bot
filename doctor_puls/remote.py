"""Клиент базы в России. Для бота выглядит как обычный Store. Адрес: doctordb://ТОКЕН@IP:ПОРТ/ОТПЕЧАТОК_СЕРТИФИКАТА"""
import copy, hashlib, hmac, http.client, json, logging, os, secrets, sqlite3, ssl, tempfile, threading, time
from pathlib import Path
from urllib.parse import urlsplit
from store import NoCredits, Store
from wire import FRESH, METHODS, READ, digest, pack, unpack

log = logging.getLogger("doctor")
class StoreDown(Exception): pass
QUIET = {"due", "mail", "take_draft"}                  # пустой ответ ничего не изменил

class RemoteStore:
    WEB = Store.WEB; f = True
    def __init__(self, url, key, path):
        u = urlsplit(url)
        if u.scheme != "doctordb" or not u.username or not u.hostname or len(u.path.strip("/")) != 64: raise ValueError("DOCTOR_DB_REMOTE: неверный формат")
        self.token, self.host, self.port, self.pin, self.key, self.path = u.username, u.hostname, u.port or 8443, u.path.strip("/").lower(), key, str(path)
        self.local, self.cache, self.lock, self.gen = threading.local(), {}, threading.Lock(), 0
        self.ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT); self.ctx.check_hostname = False; self.ctx.verify_mode = ssl.CERT_NONE; self.ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    def _conn(self, timeout):
        c = getattr(self.local, "c", None)
        if c is None:
            c = http.client.HTTPSConnection(self.host, self.port, timeout=timeout, context=self.ctx); c.connect()
            got = hashlib.sha256(c.sock.getpeercert(binary_form=True)).hexdigest()       # чужому серверу токен не отправляем
            if not hmac.compare_digest(got, self.pin): c.close(); raise StoreDown("certificate")
            self.local.c = c
        c.sock.settimeout(timeout); return c
    def _drop(self):
        c = getattr(self.local, "c", None); self.local.c = None
        if c: c.close()
    def _send(self, path, body, timeout=20, kind="application/json"):
        err = None
        for n in range(3):                              # повтор безопасен: сервер узнаёт номер запроса и не делает дважды
            try:
                c = self._conn(timeout); c.request("POST", path, body, {"Authorization": "Bearer " + self.token, "Content-Type": kind}); r = c.getresponse(); d = r.read()
                if r.status == 200: return d
                self._drop()
                if r.status in (400, 401, 409, 413): raise StoreDown(f"http {r.status}")
                err = f"http {r.status}"
            except (OSError, http.client.HTTPException) as e: self._drop(); err = type(e).__name__
            time.sleep(.3 * (n + 1))
        raise StoreDown(err)
    def _rpc(self, m, a, k):
        body = json.dumps({"id": secrets.token_hex(12), "m": m, "a": pack(list(a)), "k": pack(k)}, ensure_ascii=False).encode()
        for n in range(2):
            d = json.loads(self._send("/rpc", body, 60 if m in ("add_doc", "doc", "docs", "put_draft", "take_draft") else 20))
            if d.get("locked"): self.unlock(); continue      # сервер перезагрузился и ждёт ключ
            break
        if "err" in d:
            if d["err"] == "NoCredits": raise NoCredits
            raise StoreDown(d["err"])
        if d.get("locked"): raise StoreDown("locked")
        return unpack(d["ok"])
    def unlock(self):
        d = json.loads(self._send("/unlock", json.dumps({"key": self.key}).encode()))
        if not d.get("ok"): raise StoreDown("key")
        return d
    def __getattr__(self, m):
        if m.startswith("_") or m not in METHODS: raise AttributeError(m)
        def call(*a, **k):
            q = (m, repr(a), repr(sorted(k.items()))) if m in READ else None
            if q:
                with self.lock: hit = self.cache.get(q); gen = self.gen
                if hit and hit[0] > time.monotonic(): return copy.deepcopy(hit[1])
            r = self._rpc(m, a, k)
            with self.lock:
                if q:
                    if m == "user":                          # мог появиться новый человек
                        for x in [x for x in self.cache if x[0] in ("prefs", "plan")]: self.cache.pop(x)
                    if gen == self.gen:
                        if len(self.cache) > 5000: self.cache.clear()
                        self.cache[q] = (time.monotonic() + 60, copy.deepcopy(r))
                elif m not in FRESH and not (m in QUIET and not r): self.cache.clear(); self.gen += 1
            return r
        return call
    def open(self):
        """Подключение при запуске. Пустой сервер в России: переносим базу, сверяем и только потом стираем прежнюю."""
        d = self.unlock(); old = Path(self.path)
        if not d["empty"]:
            if old.exists(): log.error("db: на Render осталась прежняя база, она не используется")
            log.info("db: Россия, связь есть"); return self
        if old.exists():
            with tempfile.TemporaryDirectory(dir=old.parent) as t:
                snap = Path(t) / "move.db"; a, b = sqlite3.connect(old), sqlite3.connect(snap)
                try: a.backup(b)
                finally: a.close(); b.close()
                mine = digest(snap); theirs = json.loads(self._send("/import", snap.read_bytes(), 600, "application/octet-stream"))["digest"]
            if mine != theirs: raise StoreDown("переезд: базы не совпали, прежняя не тронута")
            self.unlock()
            for x in ("", "-wal", "-shm"): Path(self.path + x).unlink(missing_ok=True)
            log.info("db: переезд в Россию завершён, записей: %s", sum(n for n, _ in mine.values()))
        else: self._send("/create", b"{}"); log.info("db: Россия, новая база")
        return self
    def pull(self, path):
        """Обратный путь: забрать копию всей базы."""
        d = self._send("/export", b"{}", 600); fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "wb") as f: f.write(d)
        return digest(path)
