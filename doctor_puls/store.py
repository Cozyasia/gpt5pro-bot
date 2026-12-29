"""SQLite: кошелёк, заказы, подписки, напоминания и зашифрованная медкарта."""
import base64, hashlib, json, secrets, sqlite3, time
from contextlib import contextmanager
from pathlib import Path
from cryptography.fernet import Fernet

DAY = 86400
CATS = {"labs": "🧪 Анализы", "imaging": "🖼 Исследования", "conclusion": "🧾 Заключения", "prescription": "💊 Назначения", "visit": "🩺 Приёмы", "other": "📎 Другое"}

class NoCredits(Exception): pass

class Store:
    def __init__(self, path, key=""):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.path = str(path)
        self.f = Fernet(base64.urlsafe_b64encode(hashlib.sha256(key.encode()).digest())) if key else None
        with self.db() as c:
            c.executescript("""
            CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, credits INTEGER NOT NULL DEFAULT 0 CHECK(credits>=0), plan TEXT DEFAULT '', until INTEGER DEFAULT 0,
              card_consent INTEGER DEFAULT 0, autosave INTEGER DEFAULT 0, profile INTEGER DEFAULT 0, created INTEGER);
            CREATE TABLE IF NOT EXISTS holds(id TEXT PRIMARY KEY, uid INTEGER, amount INTEGER);
            CREATE TABLE IF NOT EXISTS ledger(id INTEGER PRIMARY KEY, uid INTEGER, delta INTEGER, reason TEXT, ts INTEGER);
            CREATE TABLE IF NOT EXISTS orders(id TEXT PRIMARY KEY, uid INTEGER, item TEXT, rub INTEGER, provider TEXT, ext_id TEXT, status TEXT, created INTEGER, paid INTEGER, UNIQUE(provider, ext_id));
            CREATE TABLE IF NOT EXISTS profiles(id INTEGER PRIMARY KEY, uid INTEGER, name BLOB);
            CREATE TABLE IF NOT EXISTS docs(id INTEGER PRIMARY KEY, uid INTEGER, profile INTEGER, cat TEXT, body BLOB, files BLOB, ts INTEGER);
            CREATE INDEX IF NOT EXISTS docs_i ON docs(uid, profile, ts);
            CREATE TABLE IF NOT EXISTS diary(id INTEGER PRIMARY KEY, uid INTEGER, profile INTEGER, body BLOB, ts INTEGER);
            CREATE INDEX IF NOT EXISTS diary_i ON diary(uid, profile, ts);
            CREATE TABLE IF NOT EXISTS drafts(uid INTEGER PRIMARY KEY, body BLOB, ts INTEGER);
            CREATE TABLE IF NOT EXISTS consents(id INTEGER PRIMARY KEY, uid INTEGER, doc TEXT, ver INTEGER, sha TEXT, ts INTEGER);
            CREATE TABLE IF NOT EXISTS web_sessions(hash TEXT PRIMARY KEY, uid INTEGER, name TEXT, till INTEGER);
            CREATE TABLE IF NOT EXISTS links(provider TEXT, ext TEXT, uid INTEGER, name TEXT, ts INTEGER, PRIMARY KEY(provider, ext));
            CREATE TABLE IF NOT EXISTS passwords(ext TEXT PRIMARY KEY, hash TEXT, reset TEXT, ts INTEGER);
            CREATE TABLE IF NOT EXISTS inbox(id INTEGER PRIMARY KEY, uid INTEGER, body TEXT, ts INTEGER);
            CREATE TABLE IF NOT EXISTS drug_web(k TEXT PRIMARY KEY, body TEXT, ts INTEGER);
            CREATE TABLE IF NOT EXISTS reminders(id INTEGER PRIMARY KEY, uid INTEGER, due INTEGER);""")
            if "diary_consent" not in [r["name"] for r in c.execute("PRAGMA table_info(users)")]:
                c.execute("ALTER TABLE users ADD COLUMN diary_consent INTEGER DEFAULT 0")
            if "terms" not in [r["name"] for r in c.execute("PRAGMA table_info(users)")]: c.execute("ALTER TABLE users ADD COLUMN terms INTEGER DEFAULT 0")
            if "country" not in [r["name"] for r in c.execute("PRAGMA table_info(users)")]: c.execute("ALTER TABLE users ADD COLUMN country TEXT DEFAULT ''")
            if "drugs" not in [r["name"] for r in c.execute("PRAGMA table_info(users)")]: c.execute("ALTER TABLE users ADD COLUMN drugs INTEGER DEFAULT 0")
            for col, kind in (("lang", "TEXT DEFAULT ''"), ("tz", "INTEGER")):
                if col not in [r["name"] for r in c.execute("PRAGMA table_info(users)")]: c.execute(f"ALTER TABLE users ADD COLUMN {col} {kind}")
            if "stars" not in [r["name"] for r in c.execute("PRAGMA table_info(orders)")]: c.execute("ALTER TABLE orders ADD COLUMN stars INTEGER DEFAULT 0")
            if "body" not in [r["name"] for r in c.execute("PRAGMA table_info(reminders)")]: c.execute("ALTER TABLE reminders ADD COLUMN body BLOB")

    @contextmanager
    def db(self):
        c = sqlite3.connect(self.path, timeout=30, isolation_level=None); c.row_factory = sqlite3.Row
        c.execute("PRAGMA journal_mode=WAL"); c.execute("PRAGMA secure_delete=ON")
        try:
            c.execute("BEGIN IMMEDIATE"); yield c
            if c.in_transaction: c.execute("COMMIT")
        except BaseException:
            if c.in_transaction: c.execute("ROLLBACK")
            raise
        finally: c.close()

    # --- вход без Telegram: внешний аккаунт -> тот же кошелёк и карта
    WEB = 6 * 10 ** 15                         # номера людей без Telegram, выше любых номеров Telegram
    def linked(self, uid):
        with self.db() as c: return [dict(r) for r in c.execute("SELECT provider,name,ext FROM links WHERE uid=?", (uid,))]
    def link_uid(self, provider, ext):
        with self.db() as c: r = c.execute("SELECT uid FROM links WHERE provider=? AND ext=?", (provider, str(ext))).fetchone(); return r["uid"] if r else None
    def link(self, provider, ext, uid, name=""):
        with self.db() as c: c.execute("INSERT OR REPLACE INTO links VALUES(?,?,?,?,?)", (provider, str(ext), uid, name[:40], int(time.time())))
    def unlink(self, uid, provider):
        with self.db() as c: c.execute("DELETE FROM links WHERE uid=? AND provider=?", (uid, provider)); c.execute("DELETE FROM passwords WHERE ext NOT IN (SELECT ext FROM links WHERE provider='mail')")
    def join(self, ext, uid, hsh, reset):
        """Вход по почте. В базе только отпечатки пароля и кода восстановления. Занятую почту не трогаем."""
        with self.db() as c:
            if not c.execute("INSERT OR IGNORE INTO links VALUES('mail',?,?,?,?)", (ext, uid, ext.split("@")[0][:40], int(time.time()))).rowcount: return False
            c.execute("INSERT OR REPLACE INTO passwords VALUES(?,?,?,?)", (ext, hsh, reset, int(time.time()))); return True
    def secret(self, ext):
        with self.db() as c: r = c.execute("SELECT p.hash,p.reset,l.uid,l.name FROM links l JOIN passwords p ON p.ext=l.ext WHERE l.provider='mail' AND l.ext=?", (ext,)).fetchone(); return dict(r) if r else None
    def set_secret(self, ext, hsh, reset=""):
        with self.db() as c: c.execute("UPDATE passwords SET hash=?,reset=CASE WHEN ?='' THEN reset ELSE ? END,ts=? WHERE ext=?", (hsh, reset, reset, int(time.time()), ext))
    def new_web(self, bonus):
        uid = self.WEB + secrets.randbelow(10 ** 15); self.user(uid, bonus); return uid
    def merge(self, src, dst, bonus=0):
        """Человек начинал на сайте, потом вошёл из Telegram: переносим всё в аккаунт Telegram. Подарок остаётся один."""
        if src == dst or src < self.WEB: return False
        with self.db() as c:
            a, b = (c.execute("SELECT * FROM users WHERE id=?", (x,)).fetchone() for x in (src, dst))
            if not a or not b: return False
            gifts = all(c.execute("SELECT COUNT(*) FROM ledger WHERE uid=? AND reason='bonus'", (x,)).fetchone()[0] for x in (src, dst)); move = max(0, a["credits"] - (bonus if gifts else 0))
            c.execute("UPDATE users SET credits=0 WHERE id=?", (src,))
            for t in ("docs", "profiles", "diary", "reminders", "orders", "consents", "links", "ledger", "inbox"): c.execute(f"UPDATE {t} SET uid=? WHERE uid=?", (dst, src))
            c.execute("INSERT OR IGNORE INTO drafts SELECT ?,body,ts FROM drafts WHERE uid=?", (dst, src)); c.execute("DELETE FROM drafts WHERE uid=?", (src,)); c.execute("DELETE FROM web_sessions WHERE uid=?", (src,))
            c.execute("UPDATE users SET credits=credits+? WHERE id=?", (move, dst)); self._log(c, dst, move, "merge")
            if a["until"] > int(time.time()):
                keep = b["until"] <= int(time.time()) or a["plan"] == "pro"
                c.execute("UPDATE users SET plan=?,until=MAX(until,?) WHERE id=?", (a["plan"] if keep else b["plan"], a["until"], dst))
            for f in ("card_consent", "diary_consent", "autosave", "profile"):
                if a[f] and not b[f]: c.execute(f"UPDATE users SET {f}=? WHERE id=?", (a[f], dst))
            c.execute("UPDATE holds SET uid=? WHERE uid=?", (dst, src)); c.execute("DELETE FROM users WHERE id=?", (src,))
        return True
    def post(self, uid, body):
        with self.db() as c: c.execute("INSERT INTO inbox(uid,body,ts) VALUES(?,?,?)", (uid, self.enc(body) if self.f else json.dumps(body), int(time.time()))); c.execute("DELETE FROM inbox WHERE uid=? AND id NOT IN (SELECT id FROM inbox WHERE uid=? ORDER BY id DESC LIMIT 30)", (uid, uid))
    def mail(self, uid):
        with self.db() as c: r = c.execute("SELECT body FROM inbox WHERE uid=? ORDER BY id", (uid,)).fetchall(); c.execute("DELETE FROM inbox WHERE uid=?", (uid,)); return [self.dec(x["body"]) if self.f else json.loads(x["body"]) for x in r]

    # --- свежая проверка лекарств: общий кэш по составу, без связи с человеком
    def drug_web(self, k, body=None, days=14):
        now = int(time.time())
        with self.db() as c:
            if body is not None: c.execute("INSERT OR REPLACE INTO drug_web VALUES(?,?,?)", (k, json.dumps(body, ensure_ascii=False), now)); c.execute("DELETE FROM drug_web WHERE ts<?", (now - days * DAY,)); return body
            r = c.execute("SELECT body FROM drug_web WHERE k=? AND ts>?", (k, now - days * DAY)).fetchone(); return json.loads(r["body"]) if r else None

    # --- кошелёк
    def user(self, uid, bonus=0):
        with self.db() as c:
            if c.execute("INSERT OR IGNORE INTO users(id,credits,created) VALUES(?,?,?)", (uid, bonus, int(time.time()))).rowcount and bonus:
                self._log(c, uid, bonus, "bonus")
            return dict(c.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone())
    def prefs(self, uid):
        """Язык, страна, пояс. Только чтение: человека не создаёт, иначе пропал бы подарок новичку."""
        with self.db() as c: r = c.execute("SELECT lang,tz,country FROM users WHERE id=?", (uid,)).fetchone(); return dict(r) if r else {}
    def _log(self, c, uid, d, why): c.execute("INSERT INTO ledger(uid,delta,reason,ts) VALUES(?,?,?,?)", (uid, d, why, int(time.time())))
    def _add(self, c, uid, n, why):
        c.execute("INSERT OR IGNORE INTO users(id,created) VALUES(?,?)", (uid, int(time.time())))
        c.execute("UPDATE users SET credits=credits+? WHERE id=?", (n, uid)); self._log(c, uid, n, why)
    def give(self, uid, n):
        with self.db() as c: self._add(c, uid, n, "owner")
    def hold(self, uid, n):
        """Резерв до ответа ИИ. Списание только после доставки."""
        hid = secrets.token_hex(8)
        with self.db() as c:
            if not c.execute("UPDATE users SET credits=credits-? WHERE id=? AND credits>=?", (n, uid, n)).rowcount: raise NoCredits
            c.execute("INSERT INTO holds VALUES(?,?,?)", (hid, uid, n))
        return hid
    def settle(self, hid, ok):
        with self.db() as c:
            h = c.execute("SELECT * FROM holds WHERE id=?", (hid,)).fetchone()
            if not h: return
            c.execute("DELETE FROM holds WHERE id=?", (hid,))
            if ok: self._log(c, h["uid"], -h["amount"], "report")
            else: c.execute("UPDATE users SET credits=credits+? WHERE id=?", (h["amount"], h["uid"]))
    def release_all(self):
        with self.db() as c: ids = [r["id"] for r in c.execute("SELECT id FROM holds")]
        for i in ids: self.settle(i, False)
    def plan(self, uid):
        u = self.user(uid); return u["plan"] if u["until"] > time.time() else ""

    # --- заказы
    def new_order(self, uid, item, rub, provider, stars=0):
        oid = secrets.token_hex(12)
        with self.db() as c: c.execute("INSERT INTO orders(id,uid,item,rub,provider,status,created,stars) VALUES(?,?,?,?,?,'new',?,?)", (oid, uid, item, rub, provider, int(time.time()), stars))
        return oid
    def bind(self, oid, ext):
        with self.db() as c: c.execute("UPDATE orders SET ext_id=?,status='pending' WHERE id=? AND status='new'", (str(ext), oid))
    def order(self, oid):
        with self.db() as c: r = c.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone(); return dict(r) if r else None
    def pending(self):
        with self.db() as c: return [dict(r) for r in c.execute("SELECT * FROM orders WHERE status='pending' AND provider!='stars' AND created>? ORDER BY created DESC LIMIT 100", (int(time.time()) - 2 * DAY,))]
    def cancel(self, oid):
        with self.db() as c: c.execute("UPDATE orders SET status='canceled' WHERE id=? AND status='pending'", (oid,))
    def charge(self, oid, charge):
        """Номер платежа Telegram нужен для возврата."""
        with self.db() as c: c.execute("UPDATE orders SET ext_id=? WHERE id=? AND provider='stars'", (charge, oid))
    def refunded(self, oid, items):
        with self.db() as c:
            if not c.execute("UPDATE orders SET status='refunded' WHERE id=? AND status='paid' AND provider='stars'", (oid,)).rowcount: return False
            o = c.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone(); it = items[o["item"]]; have = c.execute("SELECT credits FROM users WHERE id=?", (o["uid"],)).fetchone()[0]
            self._add(c, o["uid"], -min(have, it["credits"]), "refund:" + oid)
            if it.get("plan"): c.execute("UPDATE users SET until=MAX(?,until-?) WHERE id=? AND plan=?", (int(time.time()), 30 * DAY, o["uid"], it["plan"]))
        return True
    def paid(self, oid, items):
        """Начислить ровно один раз. True, если начислили сейчас."""
        now = int(time.time())
        with self.db() as c:
            if not c.execute("UPDATE orders SET status='paid',paid=? WHERE id=? AND status IN ('pending','canceled')", (now, oid)).rowcount: return False
            o = c.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone(); it = items[o["item"]]
            self._add(c, o["uid"], it["credits"], "order:" + oid)
            if it.get("plan"):
                u = c.execute("SELECT plan,until FROM users WHERE id=?", (o["uid"],)).fetchone()
                base = max(now, u["until"]) if u["plan"] == it["plan"] else now
                c.execute("UPDATE users SET plan=?,until=? WHERE id=?", (it["plan"], base + 30 * DAY, o["uid"]))
        return True
    def stats(self):
        with self.db() as c:
            g = lambda q: c.execute(q).fetchone()[0] or 0
            return dict(users=g("SELECT COUNT(*) FROM users"), reports=g("SELECT COUNT(*) FROM ledger WHERE reason='report'"), paid=g("SELECT COUNT(*) FROM orders WHERE status='paid'"), rub=g("SELECT SUM(rub) FROM orders WHERE status='paid'"), stars=g("SELECT SUM(stars) FROM orders WHERE status='paid'"))

    # --- медкарта
    def enc(self, v): return self.f.encrypt(json.dumps(v, ensure_ascii=False).encode())
    def dec(self, b): return json.loads(self.f.decrypt(b))
    def set(self, uid, field, v):
        assert field in ("card_consent", "autosave", "profile", "diary_consent", "terms", "country", "drugs", "lang", "tz")
        with self.db() as c: c.execute(f"UPDATE users SET {field}=? WHERE id=?", (v, uid))
    def open_card(self, uid):
        self.set(uid, "card_consent", int(time.time()))
        if not self.profiles(uid): self.add_profile(uid, "Я")
    def profiles(self, uid):
        with self.db() as c: return [(r["id"], self.dec(r["name"])) for r in c.execute("SELECT * FROM profiles WHERE uid=? ORDER BY id", (uid,))]
    def add_profile(self, uid, name, own=True):
        with self.db() as c:
            pid = c.execute("INSERT INTO profiles(uid,name) VALUES(?,?)", (uid, self.enc(name[:40]))).lastrowid
            c.execute("UPDATE users SET profile=? WHERE id=?", (pid, uid))
            if own: c.execute("UPDATE diary SET profile=? WHERE uid=? AND profile=0", (pid, uid))
            return pid
    def rename(self, uid, pid, name):
        with self.db() as c: c.execute("UPDATE profiles SET name=? WHERE id=? AND uid=?", (self.enc(name[:40]), pid, uid))
    def used_profiles(self, uid):
        with self.db() as c: return {r[0] for r in c.execute("SELECT DISTINCT profile FROM docs WHERE uid=?", (uid,))}
    # --- черновик разбора: ждёт оплаты подписки не дольше 2 дней
    def put_draft(self, uid, d):
        with self.db() as c: c.execute("INSERT OR REPLACE INTO drafts VALUES(?,?,?)", (uid, self.enc(d), int(time.time())))
    def take_draft(self, uid):
        with self.db() as c:
            r = c.execute("SELECT body FROM drafts WHERE uid=? AND ts>?", (uid, int(time.time()) - 2 * DAY)).fetchone()
            c.execute("DELETE FROM drafts WHERE uid=?", (uid,)); return self.dec(r["body"]) if r else None
    def choose(self, uid, pid):
        if pid in dict(self.profiles(uid)): self.set(uid, "profile", pid)
    def add_doc(self, uid, meta, report, files):
        cat = meta.get("category") if meta.get("category") in CATS else "other"
        with self.db() as c:
            pid = c.execute("SELECT profile FROM users WHERE id=?", (uid,)).fetchone()[0]
            return c.execute("INSERT INTO docs(uid,profile,cat,body,files,ts) VALUES(?,?,?,?,?,?)", (uid, pid, cat, self.enc({"meta": meta, "report": report}), self.enc(files), int(time.time()))).lastrowid
    def _doc(self, r, files=False):
        d = {"id": r["id"], "cat": r["cat"], "ts": r["ts"], **self.dec(r["body"])}
        if files: d["files"] = self.dec(r["files"])
        return d
    def docs(self, uid, cat=""):
        with self.db() as c:
            return [self._doc(r) for r in c.execute("SELECT id,cat,ts,body FROM docs WHERE uid=? AND profile=(SELECT profile FROM users WHERE id=?) AND (?='' OR cat=?) ORDER BY ts DESC LIMIT 200", (uid, uid, cat, cat))]
    def doc(self, uid, did):
        with self.db() as c: r = c.execute("SELECT * FROM docs WHERE uid=? AND id=?", (uid, did)).fetchone(); return self._doc(r, True) if r else None
    def del_doc(self, uid, did):
        with self.db() as c: c.execute("DELETE FROM docs WHERE uid=? AND id=?", (uid, did))
    # --- вход на сайт: в базе только отпечаток ключа
    def web_add(self, hsh, uid, name, life):
        now = int(time.time())
        with self.db() as c:
            c.execute("DELETE FROM web_sessions WHERE till<? OR hash IN (SELECT hash FROM web_sessions WHERE uid=? ORDER BY till DESC LIMIT -1 OFFSET 9)", (now, uid))
            c.execute("INSERT INTO web_sessions VALUES(?,?,?,?)", (hsh, uid, name, now + life))
    def web_get(self, hsh):
        with self.db() as c: r = c.execute("SELECT * FROM web_sessions WHERE hash=? AND till>?", (hsh, int(time.time()))).fetchone(); return dict(r) if r else None
    def web_del(self, hsh):
        with self.db() as c: c.execute("DELETE FROM web_sessions WHERE hash=?", (hsh,))
    def web_out(self, uid):
        with self.db() as c: c.execute("DELETE FROM web_sessions WHERE uid=?", (uid,))
    def accept(self, uid, doc, ver, sha=""):
        """Журнал согласий: кто, какую редакцию и когда принял. Нужен, чтобы подтвердить согласие (ст. 9 152-ФЗ)."""
        with self.db() as c: c.execute("INSERT INTO consents(uid,doc,ver,sha,ts) VALUES(?,?,?,?,?)", (uid, doc, ver, sha, int(time.time())))
    def accepted(self, uid, doc, ver):
        with self.db() as c: return bool(c.execute("SELECT 1 FROM consents WHERE uid=? AND doc=? AND ver=? AND id>IFNULL((SELECT MAX(id) FROM consents WHERE uid=? AND doc='revoked'),0)", (uid, doc, ver, uid)).fetchone())
    def del_card(self, uid):
        with self.db() as c:
            for t in ("docs", "profiles", "reminders", "diary", "drafts"): c.execute(f"DELETE FROM {t} WHERE uid=?", (uid,))
            c.execute("UPDATE users SET card_consent=0,autosave=0,profile=0,diary_consent=0 WHERE id=?", (uid,))
    # --- дневник
    def diary_add(self, uid, k, v, n):
        with self.db() as c: c.execute("INSERT INTO diary(uid,profile,body,ts) SELECT id,profile,?,? FROM users WHERE id=?", (self.enc({"k": k, "v": v, "n": n}), int(time.time()), uid))
    def diary(self, uid):
        with self.db() as c: r = c.execute("SELECT * FROM diary WHERE uid=? AND profile=(SELECT profile FROM users WHERE id=?) ORDER BY id DESC LIMIT 500", (uid, uid)).fetchall()
        return [{"id": x["id"], "ts": x["ts"], **self.dec(x["body"])} for x in reversed(r)]
    def diary_pop(self, uid):
        with self.db() as c: return c.execute("DELETE FROM diary WHERE id=(SELECT MAX(id) FROM diary WHERE uid=? AND profile=(SELECT profile FROM users WHERE id=?))", (uid, uid)).rowcount
    def diary_clear(self, uid):
        with self.db() as c: c.execute("DELETE FROM diary WHERE uid=? AND profile=(SELECT profile FROM users WHERE id=?)", (uid, uid))
    def remind(self, uid, days):
        with self.db() as c: c.execute("INSERT INTO reminders(uid,due) VALUES(?,?)", (uid, int(time.time()) + days * DAY))
    def visit_add(self, uid, text, dues):
        g = secrets.token_hex(4)
        with self.db() as c:
            for x in dues: c.execute("INSERT INTO reminders(uid,due,body) VALUES(?,?,?)", (uid, int(x), self.enc({"t": text, "g": g})))
        return g
    def reminders(self, uid):
        """Ближайшие напоминания, визит показываем одной строкой."""
        with self.db() as c: r = c.execute("SELECT * FROM reminders WHERE uid=? ORDER BY due", (uid,)).fetchall()
        out = {}
        for x in r:
            b = self.dec(x["body"]) if x["body"] else {"t": "", "g": f"n{x['id']}"}
            out.setdefault(b["g"], {"due": x["due"], "ids": [], **b})["ids"].append(x["id"])
        return list(out.values())
    def remind_del(self, uid, g):
        ids = [i for r in self.reminders(uid) if r["g"] == g for i in r["ids"]]
        with self.db() as c: c.executemany("DELETE FROM reminders WHERE id=? AND uid=?", [(i, uid) for i in ids])
        return bool(ids)
    def due(self):
        with self.db() as c:
            c.execute("DELETE FROM drafts WHERE ts<?", (int(time.time()) - 2 * DAY,))
            r = [dict(x) for x in c.execute("SELECT * FROM reminders WHERE due<=? LIMIT 50", (int(time.time()),))]
            c.executemany("DELETE FROM reminders WHERE id=?", [(x["id"],) for x in r]); return r
