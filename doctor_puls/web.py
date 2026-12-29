"""Кабинет на сайте: второй экран того же доктора. Логика вся в bot.py, здесь вход, лента сообщений и JSON для экранов."""
import asyncio, base64, hashlib, hmac, json, logging, os, re, secrets, time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace as N
from urllib.parse import parse_qsl, unquote
from aiohttp import web
import httpx
import core, diary, geo, i18n, legal, pay, place, seo, visit
from store import CATS

log = logging.getLogger("doctor")
HERE = Path(__file__).parent; SITE = HERE.parent / "doctor_site"
URL = os.environ.get("SITE_URL", "").rstrip("/")
B = None                                                 # модуль bot: он запущен как __main__, поэтому передаётся в start()
TG = None
ABC = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
CODE_TTL, LIFE = 600, 30 * 86400
codes: dict[str, tuple] = {}
fails: deque = deque()
tickets: dict[str, tuple] = {}
W: dict[int, "Feed"] = {}
parse_slots = asyncio.Semaphore(2)

@dataclass
class Feed:
    items: list = field(default_factory=list)
    n: int = 0
    blobs: dict = field(default_factory=dict)
    data: set = field(default_factory=set)
    tasks: set = field(default_factory=set)
    hits: dict = field(default_factory=dict)
    def add(self, **x):
        self.n += 1; self.items.append({"id": self.n, **x})
        if len(self.items) > 300: del self.items[:50]
        return self.n
    def file(self, body, name, mime, text="", kb=None):
        while self.blobs and (len(self.blobs) >= 20 or sum(len(b[0]) for b in self.blobs.values()) + len(body) > 25_000_000): self.blobs.pop(next(iter(self.blobs)))
        k = secrets.token_urlsafe(12); self.blobs[k] = (body, name, mime)
        self.add(who="bot", kind="photo" if mime.startswith("image/") else "file", blob=k, name=name, text=text, kb=self.keys(kb))
    def keys(self, m, uid=None):
        out = []; m = B.trkb(m, B.lang(uid)) if uid else m
        for row in getattr(m, "inline_keyboard", None) or ():
            r = []
            for b in row:
                if b.url: r.append({"t": b.text, "u": b.url})
                elif b.callback_data: self.data.add(b.callback_data); r.append({"t": b.text, "d": b.callback_data})
            out.append(r)
        return out

def feed(uid): return W.setdefault(uid, Feed())
def drop(uid):
    f = W.pop(uid, None)
    for t in list(f.tasks) if f else (): t.cancel()

def fit(uid, text):
    p = B.db.prefs(uid); return i18n.tr(text, "en", p["country"] or "") if p.get("lang") == "en" else core.sos_fit(text, p.get("country"))
class Msg:
    """Сообщение Telegram глазами bot.py: ответы попадают в ленту сайта."""
    photo = caption = document = voice = audio = None
    def __init__(self, uid, text=""): self.uid = self.chat_id = uid; self.text = text
    async def reply_text(self, text, parse_mode=None, reply_markup=None, **k):
        text = fit(self.uid, text)
        f = feed(self.uid); f.add(who="bot", kind="text", text=text, html=parse_mode == "HTML", kb=f.keys(reply_markup, self.uid)); return N(photo=[])
    async def reply_document(self, doc, caption="", reply_markup=None, **k):
        name = doc.filename or "file"; feed(self.uid).file(doc.input_file_content, name, "application/pdf" if name.lower().endswith(".pdf") else "application/octet-stream", fit(self.uid, caption or ""), B.trkb(reply_markup, B.lang(self.uid)))
    async def reply_photo(self, photo, caption="", reply_markup=None, **k):
        if caption != B.HELLO: feed(self.uid).file(photo, "grafik.png", "image/png", fit(self.uid, caption or ""), reply_markup)
        return N(photo=[])

class Bot:
    username = ""
    async def send_chat_action(self, *a, **k): pass
    async def send_message(self, uid, text, **k): return await Msg(uid).reply_text(text, **k)

def update(uid, text="", data=""):
    m, bot = Msg(uid, text), Bot(); bot.username = getattr(TG, "username", "")
    async def ok(*a, **k): pass
    return N(effective_user=N(id=uid), effective_chat=N(type="private"), effective_message=m, callback_query=N(data=data, answer=ok, message=m), get_bot=lambda: bot), N(bot=bot, back=URL + "/app#balance", args=[])

# --- вход
def h(x): return hashlib.sha256(x.encode()).hexdigest()
def allowed(uid): return B.OPEN or uid == B.OWNER or uid in B.ALLOWED
def new_code(uid, name):
    now = time.time()
    for k in [k for k, v in codes.items() if v[2] < now or v[0] == uid]: codes.pop(k, None)
    c = "".join(secrets.choice(ABC) for _ in range(8)); codes[h(c)] = (uid, (name or "")[:40], now + CODE_TTL); return c
def find_code(text):
    now = time.time()
    while fails and fails[0] < now - 600: fails.popleft()
    if len(fails) >= 200: raise web.HTTPTooManyRequests()
    k = h(re.sub(r"[^A-Z0-9]", "", str(text or "").upper())[:16]); v = codes.get(k)
    if not v or v[2] < now: fails.append(now); return None, None
    return k, v
def cookie(r, v, age): r.set_cookie("dp", v, max_age=age, path="/doctor", httponly=True, secure=not URL.startswith("http://"), samesite="Strict")

HOST = URL.split("/")[2] if URL.startswith("http") else ""; ROOT = "/".join(URL.split("/")[:3]); OWN = bool(HOST) and not HOST.endswith(".onrender.com") and "localhost" not in HOST
def who(req):
    if "ticket" in req: return req["ticket"], ""             # скачивание по временной ссылке
    t = req.cookies.get("dp", ""); s = B.db.web_get(h(t)) if len(t) > 30 else None
    if not s or not allowed(s["uid"]): raise web.HTTPUnauthorized()
    i18n.enter(B.db.prefs(s["uid"])); return s["uid"], s["name"]

R = web.RouteTableDef()
def loc(x):
    """Русские подписи в ответах на английский: только тексты бота, ключи не трогаем."""
    return i18n.tr(x) if isinstance(x, str) else [loc(v) for v in x] if isinstance(x, list) else {k: loc(v) for k, v in x.items()} if isinstance(x, dict) else x
def js(x, **k):
    if i18n.en(): x = loc(x)
    return web.json_response(x, dumps=lambda v: json.dumps(v, ensure_ascii=False), **k)
def bad(t, code=400): return js({"error": t}, status=code)

@web.middleware
async def guard(req, handler):
    if OWN and req.method == "GET" and req.host.split(":")[0] != HOST and req.headers.get("X-Doctor-Front") != "1" and not req.path.startswith("/doctor/api/"):      # со старого адреса и с www ведём на свой домен
        raise web.HTTPFound(ROOT + (req.path_qs if req.path.startswith("/doctor/app") or not req.path.startswith("/doctor") else "/"))
    api = req.path.startswith("/doctor/api/"); i18n.enter({"lang": req.headers["X-Lang"] if req.headers.get("X-Lang") in i18n.LANGS else page_lang(req)})
    try:
        if req.method == "POST":                          # чужой сайт не сможет отправить запрос от имени человека
            o = req.headers.get("Origin", "")
            if req.headers.get("X-Doctor") != "1" or (o and URL and o != "/".join(URL.split("/")[:3])): return bad("Обновите страницу и попробуйте снова.", 403)
        r = await handler(req)
    except web.HTTPException as e:
        if not api or e.status < 400: raise
        r = bad({401: "Войдите заново.", 403: "Сначала примите условия.", 413: "Файл больше 15 МБ.", 429: "Слишком часто. Подождите немного и повторите."}.get(e.status, "Не найдено."), e.status)
    except (json.JSONDecodeError, KeyError, TypeError, ValueError, UnicodeDecodeError): r = bad("Не понял запрос.")
    except asyncio.CancelledError: raise
    except Exception as e: log.error("web: %s", type(e).__name__); r = bad("Не получилось. Попробуйте через минуту.", 500)
    csp = r.headers.pop("X-Csp", "")
    r.headers.update({"Permissions-Policy": "microphone=(self), camera=(self), geolocation=()", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "X-Frame-Options": "DENY", "X-Robots-Tag": "noindex", "Strict-Transport-Security": "max-age=31536000",
        "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; font-src 'self'; connect-src 'self'; manifest-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"})
    if csp: r.headers["Content-Security-Policy"] = csp
    if csp and OWN: r.headers.pop("X-Robots-Tag", None)
    if api: r.headers["Cache-Control"] = "no-store"
    return r

async def body(req):
    d = await req.json()
    if not isinstance(d, dict): raise ValueError
    return d
def busy_check(uid, limit=60, kind="any"):
    f = feed(uid); now = time.time(); q = f.hits.setdefault(kind, deque())
    while q and q[0] < now - 60: q.popleft()
    if len(q) >= limit: raise web.HTTPTooManyRequests()
    q.append(now); return f
def ready(uid):
    s = B.sess(uid); B.agreed(uid, s)
    if not s.consent: raise web.HTTPForbidden()
    return s
def run(uid, coro):
    """Разбор идёт минуты: отвечаем сразу, результат придёт в ленту."""
    f = feed(uid)
    async def go():
        try: await coro
        except Exception as e: log.error("web task: %s", type(e).__name__); await Msg(uid).reply_text("Не получилось. Попробуйте ещё раз. Если вам плохо, звоните 103 или 112.")
    t = asyncio.create_task(go()); f.tasks.add(t); t.add_done_callback(f.tasks.discard)

@R.post("/doctor/api/peek")
async def peek(req):
    _, v = find_code((await body(req)).get("code"))
    return js({"name": v[1]}) if v else bad("Код не подошёл или устарел. Возьмите новый в боте: команда /site.")

@R.post("/doctor/api/login")
async def login(req):
    k, v = find_code((await body(req)).get("code"))
    if not v or not allowed(v[0]): return bad("Код не подошёл или устарел. Возьмите новый в боте: команда /site.")
    codes.pop(k, None); t = secrets.token_urlsafe(32); B.db.web_add(h(t), v[0], v[1], LIFE); r = js({"ok": True}); cookie(r, t, LIFE)
    if TG:
        try: await TG.send_message(v[0], "🌐 Выполнен вход в кабинет на сайте. Если это не вы, нажмите кнопку.", reply_markup=B.kb([("🚪 Выйти на всех устройствах", "w:out")]))
        except Exception as e: log.warning("web login note: %s", type(e).__name__)
    return r

def tg_user(data, token, age=3600):
    """Подпись Telegram: данные пришли из нашего бота и не подделаны. -> (id, имя) или None."""
    try: p = dict(parse_qsl(str(data)[:8000], keep_blank_values=True, strict_parsing=True))
    except ValueError: return None
    sign = p.pop("hash", ""); key = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    good = hmac.new(key, "\n".join(f"{k}={p[k]}" for k in sorted(p)).encode(), hashlib.sha256).hexdigest()
    try:
        if not hmac.compare_digest(good.encode(), sign.encode()) or not -60 <= time.time() - int(p["auth_date"]) <= age: return None
        x = json.loads(p["user"]); return int(x["id"]), str(x.get("first_name", ""))[:40]
    except (KeyError, ValueError, TypeError): return None

@R.post("/doctor/api/tg")
async def tg_login(req):
    """Кабинет открыт внутри Telegram: вход без кода."""
    v = tg_user((await body(req)).get("data"), TG.token)
    if not v: return bad("Окно устарело. Закройте его и откройте кабинет из бота ещё раз.")
    if not allowed(v[0]): return bad("Идёт закрытый тест, кабинет скоро откроется для всех.")
    t = req.cookies.get("dp", ""); s = B.db.web_get(h(t)) if len(t) > 30 else None
    if s and s["uid"] == v[0]: return js({"ok": True})
    t = secrets.token_urlsafe(32); B.db.web_add(h(t), *v, LIFE); r = js({"ok": True}); cookie(r, t, LIFE); return r

# --- своя регистрация: почта и пароль
MAILRX = re.compile(r"[^@\s<>\"']{1,64}@[^@\s<>\"']{1,180}\.[^@\s<>\"'.]{2,24}")
tries: dict[str, deque] = {}; gifts: deque = deque()
GIFT_IP, GIFT_DAY = 3, 150                                  # подарков в сутки: на один адрес и всего. Иначе кредиты соберут роботы
def ip(req):
    """Адрес посетителя. Через российский сервер его передаёт сам этот сервер."""
    x = req.headers.get("X-Forwarded-For", "").split(",")[0].strip()
    return h("ip" + ((x if req.headers.get("X-Doctor-Front") == "1" else req.headers.get("CF-Connecting-IP") or x) or req.remote or ""))
def over(k, limit, span=900, add=True):
    """Счётчик попыток в памяти."""
    now = time.time()
    if len(tries) > 20000: tries.clear()
    q = tries.setdefault(k, deque())
    while q and q[0] < now - span: q.popleft()
    if len(q) >= limit: return True
    if add: q.append(now)
    return False
def gift(req):
    now = time.time()
    while gifts and gifts[0] < now - 86400: gifts.popleft()
    if len(gifts) >= GIFT_DAY or over("gift" + ip(req), GIFT_IP, 86400): return 0
    gifts.append(now); return B.BONUS
def scr(p, salt): return hashlib.scrypt(p.encode(), salt=salt, n=2 ** 14, r=8, p=5, maxmem=64 * 2 ** 20, dklen=32)
async def pw_new(p): salt = secrets.token_bytes(16); return salt.hex() + "$" + (await asyncio.to_thread(scr, p, salt)).hex()
async def pw_ok(p, stored):
    salt, good = (stored or "00" * 16 + "$" + "00" * 32).split("$"); return hmac.compare_digest((await asyncio.to_thread(scr, p, bytes.fromhex(salt))).hex(), good) and bool(stored)
def rescue(): c = "".join(secrets.choice(ABC) for _ in range(16)); return "-".join(c[i:i + 4] for i in range(0, 16, 4)), h("rs" + c)
def cred(x, new=True):
    m, p = str(x.get("mail") or "").strip().lower()[:254], str(x.get("pw") or "")
    if not MAILRX.fullmatch(m): return m, p, "Проверьте адрес почты."
    if new and len(p) < 8: return m, p, "Пароль слишком короткий. Нужно от 8 символов."
    if len(p) > 200: return m, p, "Пароль слишком длинный."
    if new and (p.lower() in (m, m.split("@")[0]) or len(set(p)) < 4 or p in ("12345678", "123456789", "1234567890", "password", "qwertyui", "qwerty123")): return m, p, "Такой пароль легко подобрать. Придумайте другой."
    return m, p, ""
def absorb(old, uid):
    """Кабинет, начатый на сайте, переходит в аккаунт Telegram. False: там сейчас идёт разбор."""
    f = W.get(old); s = B.S.get(old)
    if (f and f.tasks) or (s and s.busy): return False
    drop(old); B.S.pop(old, None); B.db.merge(old, uid, B.BONUS); return True
def let_in(uid, name, **k): t = secrets.token_urlsafe(32); B.db.web_add(h(t), uid, name, LIFE); r = js({"ok": True, **k}); cookie(r, t, LIFE); return r
SLOW = "Слишком много попыток. Подождите 15 минут."
@R.post("/doctor/api/join")
async def join(req):
    """Новый кабинет или вход по почте для уже открытого кабинета Telegram."""
    x = await body(req); uid = who(req)[0] if x.get("link") else 0; m, p, err = cred(x)
    if err: return bad(err)
    if not uid and not B.OPEN: return bad("Идёт закрытый тест, кабинет скоро откроется для всех.", 403)
    if over("join" + ip(req), 10): return bad(SLOW, 429)
    if B.db.link_uid("mail", m): return bad("Эта почта уже зарегистрирована. Нажмите «Вход».")
    if uid and "mail" in [v["provider"] for v in B.db.linked(uid)]: return bad("Вход по почте уже подключён.")
    code, rs = rescue(); hsh = await pw_new(p); n = 0 if uid else gift(req); to = uid or B.db.new_web(n)
    if not B.db.join(m, to, hsh, rs): return bad("Эта почта уже зарегистрирована. Нажмите «Вход».")
    if uid: return js({"ok": True, "code": code})
    L = req.headers.get("X-Lang"); B.db.set(to, "lang", L if L in i18n.LANGS else "ru"); return let_in(to, m.split("@")[0][:40], code=code, gift=n)
@R.post("/doctor/api/enter")
async def enter(req):
    x = await body(req); uid = who(req)[0] if x.get("link") else 0; m, p, err = cred(x, False)
    if err: return bad(err)
    if over("m" + m, 8, add=False) or over("in" + ip(req), 40): return bad(SLOW, 429)
    v = B.db.secret(m)
    if not await pw_ok(p, v and v["hash"]): over("m" + m, 8); return bad("Почта или пароль не подошли.")
    if uid:                                                  # из кабинета Telegram подключают кабинет, начатый на сайте
        if v["uid"] == uid: return js({"ok": True})
        if v["uid"] < B.db.WEB or uid >= B.db.WEB: return bad("Эта почта уже подключена к другому кабинету.")
        if not absorb(v["uid"], uid): return bad("В том кабинете идёт разбор. Подождите и повторите.")
        return js({"ok": True})
    if not allowed(v["uid"]): return bad("Идёт закрытый тест, кабинет скоро откроется для всех.", 403)
    return let_in(v["uid"], v["name"])
@R.post("/doctor/api/reset")
async def reset(req):
    """Новый пароль по коду восстановления. Код одноразовый, все прежние входы закрываются."""
    x = await body(req); m, p, err = cred(x)
    if err: return bad(err)
    if over("rs" + m, 8) or over("in" + ip(req), 40): return bad(SLOW, 429)
    v = B.db.secret(m); got = h("rs" + re.sub(r"[^A-Z0-9]", "", str(x.get("code") or "").upper()))
    if not v or not hmac.compare_digest(got, v["reset"]): return bad("Почта или код восстановления не подошли.")
    code, rs = rescue(); B.db.set_secret(m, await pw_new(p), rs); B.db.web_out(v["uid"]); tries.pop("m" + m, None); return let_in(v["uid"], v["name"], code=code)
@R.post("/doctor/api/password")
async def password(req):
    """Смена пароля в кабинете. Остальные устройства выходят."""
    uid, name = who(req); x = await body(req); mine = next((a for a in [str(x.get("mail") or "").strip().lower()] if B.db.link_uid("mail", a) == uid), "")
    if not mine: return bad("Почта или пароль не подошли.")
    m, p, err = cred(x)
    if err: return bad(err)
    if over("m" + mine, 8, add=False): return bad(SLOW, 429)
    if not await pw_ok(str(x.get("old") or "")[:200], B.db.secret(mine)["hash"]): over("m" + mine, 8); return bad("Почта или пароль не подошли.")
    code, rs = rescue(); B.db.set_secret(mine, await pw_new(p), rs); B.db.web_out(uid); return let_in(uid, name, code=code)

# --- вход через Яндекс ID: один человек, один баланс
YA_ID, YA_KEY = os.environ.get("YANDEX_ID", "").strip(), os.environ.get("YANDEX_SECRET", "").strip()
states: dict[str, tuple] = {}
def ya_on(): return bool(YA_ID and YA_KEY)
@R.post("/doctor/api/yandex")
async def ya_start(req):
    if not ya_on(): return bad("Вход через Яндекс пока не подключён.")
    x = await body(req); uid = who(req)[0] if x.get("link") else 0; now = time.time()
    for k in [k for k, v in states.items() if v[2] < now]: states.pop(k, None)
    if len(states) > 5000: raise web.HTTPTooManyRequests()
    st, ver = secrets.token_urlsafe(24), secrets.token_urlsafe(48); states[st] = (uid, ver, now + 600)
    from urllib.parse import urlencode
    ch = base64.urlsafe_b64encode(hashlib.sha256(ver.encode()).digest()).decode().rstrip("=")
    y = js({"url": "https://oauth.yandex.ru/authorize?" + urlencode({"response_type": "code", "client_id": YA_ID, "redirect_uri": URL + "/yandex", "state": st, "code_challenge": ch, "code_challenge_method": "S256"})})
    y.set_cookie("ys", st, max_age=600, path="/doctor/yandex", httponly=True, secure=not URL.startswith("http://"), samesite="Lax"); return y
async def ya_person(code, ver):
    async with httpx.AsyncClient(timeout=20) as c:
        a = await c.post("https://oauth.yandex.ru/token", data={"grant_type": "authorization_code", "code": code, "client_id": YA_ID, "client_secret": YA_KEY, "code_verifier": ver}); a.raise_for_status()
        b = await c.get("https://login.yandex.ru/info", params={"format": "json"}, headers={"Authorization": "OAuth " + a.json()["access_token"]}); b.raise_for_status(); d = b.json()
    if d.get("client_id") != YA_ID or not d.get("id"): raise ValueError("yandex")
    return str(d["id"]), str(d.get("first_name") or d.get("login") or "")[:40]
@R.get("/doctor/yandex")
async def ya_back(req):
    """Возврат от Яндекса. Метка входа должна совпасть с той, что лежит в этом же браузере."""
    st = req.query.get("state", ""); v = states.pop(st, None)
    def go(q=""): x = web.Response(text=f'<!DOCTYPE html><meta charset="utf-8"><meta http-equiv="refresh" content="0;url=/doctor/app{q}"><p><a href="/doctor/app{q}">Открыть кабинет / Open the account</a></p>', content_type="text/html", headers={"Cache-Control": "no-store"}); x.del_cookie("ys", path="/doctor/yandex"); return x
    if not v or v[2] < time.time() or not hmac.compare_digest(req.cookies.get("ys", ""), st) or not req.query.get("code"): return go("#ya-fail")
    try: ext, name = await ya_person(req.query["code"][:200], v[1])
    except Exception as e: log.error("yandex: %s", type(e).__name__); return go("#ya-fail")
    old, uid = B.db.link_uid("yandex", ext), v[0]
    if uid:                                                # подключают Яндекс к открытому кабинету
        if old and old != uid:
            if old < B.db.WEB: return go("#ya-busy")       # этот Яндекс уже у другого аккаунта Telegram
            if uid >= B.db.WEB: return go("#ya-busy")
            if not absorb(old, uid): return go("#ya-wait")
        B.db.link("yandex", ext, uid, name); return go("#more")
    if not old:
        if not B.OPEN: return go("#ya-closed")
        old = B.db.new_web(gift(req)); B.db.link("yandex", ext, old, name); L = req.cookies.get("dl"); B.db.set(old, "lang", L if L in i18n.LANGS else "ru")
    if not allowed(old): return go("#ya-closed")
    t = secrets.token_urlsafe(32); B.db.web_add(h(t), old, name, LIFE); x = go(); cookie(x, t, LIFE); return x
@R.post("/doctor/api/unlink")
async def ya_off(req):
    uid, _ = who(req)
    if uid >= B.db.WEB: return bad("Яндекс можно отключить только в кабинете, открытом из Telegram.")
    B.db.unlink(uid, "yandex"); return js({"ok": True})

def audio(b): return "webm" if b[:4] == b"\x1aE\xdf\xa3" else "ogg" if b[:4] == b"OggS" else "mp4" if b[4:8] == b"ftyp" else "mp3" if b[:3] == b"ID3" or b[:2] in (b"\xff\xfb", b"\xff\xf3") else "wav" if b[:4] == b"RIFF" and b[8:12] == b"WAVE" else ""
@R.post("/doctor/api/voice")
async def voice(req):
    uid, _ = who(req); busy_check(uid, 10, "voice"); s = ready(uid)
    if (req.content_length or 0) > 8_000_000: raise web.HTTPRequestEntityTooLarge(8_000_000, req.content_length)
    data = await req.read(); ext = audio(data)
    if not ext: return bad("Не удалось прочитать запись. Напишите текстом.")
    async def got(): return data
    u, c = update(uid); run(uid, B.hear(u, c, s, got, ext)); return js({"ok": True})

SAVE = re.compile(r"/doctor/api/(blob/[\w\-]+|card/pdf|card/\d+/file/\d+|diary/pdf)")
@R.post("/doctor/api/ticket")
async def ticket(req):
    """Окно Telegram само файлы не сохраняет: даём ссылку на 2 минуты для браузера."""
    uid, _ = who(req); p = str((await body(req)).get("path", "")); now = time.time(); busy_check(uid, 20, "ticket")
    if not SAVE.fullmatch(p): return bad("Файл не найден.", 404)
    for k in [k for k, v in tickets.items() if v[2] < now]: tickets.pop(k, None)
    k = secrets.token_urlsafe(24); tickets[k] = (uid, p, now + 120); return js({"url": f"{URL}/get/{k}"})
@R.get("/doctor/get/{k}")
async def ticket_get(req):
    v = tickets.get(req.match_info["k"])
    if not v or v[2] < time.time() or not allowed(v[0]): return web.Response(text="Ссылка устарела. Нажмите «Скачать» в кабинете ещё раз.", status=410)
    r = req.clone(rel_url=v[1]); r["ticket"] = v[0]; m = await req.app.router.resolve(r); r._match_info = m
    x = await m.handler(r); x.headers["Cache-Control"] = "no-store"; return x

@R.post("/doctor/api/logout")
async def logout(req):
    t = req.cookies.get("dp", ""); B.db.web_del(h(t)); r = js({"ok": True}); cookie(r, "", 0); return r

@R.get("/doctor/api/me")
async def me(req):
    uid, name = who(req); s = B.sess(uid); B.agreed(uid, s); a = B.db.user(uid, B.BONUS); p = B.plan(uid)
    ps = B.db.profiles(uid) if B.db.f else []
    return js({"name": name, "credits": a["credits"], "owner": uid == B.OWNER, "plan": p, "until": diary.day(a["until"], "%d.%m.%Y") if p and uid != B.OWNER else "",
        "consent": s.consent, "lang": a["lang"] or ("ru" if s.consent else ""), "tz": a["tz"], "zone": i18n.zone_label(), "offer": B.db.accepted(uid, "offer", legal.VER), "ask": legal.ask().split("\n\n", 1)[1], "country": a["country"] or "", "place": geo.name(a["country"] or "", i18n.en()), "sos": core.sos_fit("Плохо прямо сейчас? Звоните 103 или 112.", "" if i18n.en() else a["country"]), "geo": [[c, geo.name(c, i18n.en())] for c in geo.C], "card": bool(a["card_consent"]), "diary": bool(a["diary_consent"]), "autosave": bool(a["autosave"]),
        "profiles": [{"id": i, "name": n} for i, n in ps], "profile": a["profile"], "price": {"deep": B.PRICE, "small": B.SMALL}, "bonus": B.BONUS,
        "items": [{"id": k, **v} for k, v in pay.ITEMS.items()], "pay": [x for x, on in (("yoo", pay.yoo_on()), ("crypto", pay.crypto_on())) if on], "mail": legal.MAIL, "all": pay.TG_ALL, "tg": uid < B.db.WEB, "yandex": ya_on(), "linked": [x["provider"] for x in B.db.linked(uid)], "email": next((x["ext"] for x in B.db.linked(uid) if x["provider"] == "mail"), "")})

@R.get("/doctor/api/legal/{k}")
async def law(req):
    k = req.match_info["k"]
    if k not in legal.DOCS: raise web.HTTPNotFound()
    return js({"html": "\n".join(legal.pages(k))})

# --- беседа
@R.get("/doctor/api/feed")
async def get_feed(req):
    uid, _ = who(req); f = feed(uid)
    if uid >= B.db.WEB:
        for x in B.db.mail(uid): f.add(who="bot", kind="text", text=x["text"], html=x["html"], kb=[])
    after = int(req.query.get("after", 0)); s = B.S.get(uid)
    if s and f.tasks: s.seen = time.time()
    return js({"n": f.n, "items": [x for x in f.items if x["id"] > after], "busy": bool(f.tasks) or bool(s and s.busy), "wait": s.wait if s else ""})

@R.post("/doctor/api/say")
async def say(req):
    uid, _ = who(req); t = str((await body(req)).get("text", "")).strip()[:6000]
    if not t: return bad("Напишите сообщение.")
    f = busy_check(uid, 30, "say"); s = ready(uid)
    f.add(who="me", kind="text", text=t); u, c = update(uid, t); run(uid, B.handle(u, c, s, t)); return js({"ok": True})

FIXED = {"new", "quick", "now", "prep", "rx", "goprep", "ok", "okd"}
@R.post("/doctor/api/button")
async def button(req):
    uid, _ = who(req); x = await body(req); d = str(x.get("d", ""))[:64]; f = busy_check(uid)
    if d not in FIXED and d not in f.data: return bad("Кнопка устарела. Откройте раздел заново.")
    if d in ("ok", "okd"):
        if d == "okd" and not B.db.accepted(uid, "offer", legal.VER): return bad("Сначала примите Соглашение.")
        u, c = update(uid, data=d); f.items.clear(); await B.on_button(u, c)
        f.items.clear()                                   # на сайте вместо первого вопроса экран с плитками
        return js({"ok": True})
    ready(uid)
    if x.get("t"): f.add(who="me", kind="text", text=str(x["t"])[:80])
    u, c = update(uid, data=d)
    if d == "new": await B.on_button(u, c); f.items.clear(); return js({"ok": True})
    run(uid, B.on_button(u, c)); return js({"ok": True})

@R.post("/doctor/api/ask")
async def ask(req):
    """Плитки на первом экране: назначения и подготовка к визиту."""
    uid, _ = who(req); k = (await body(req))["kind"]; busy_check(uid); s = ready(uid)
    if k not in ("prep", "rx", "drug"): return bad("Нет такого раздела.")
    u, _ = update(uid); await B.ask_for(u, s, k); return js({"ok": True})

def sniff(b):
    return ("application/pdf" if b[:5] == b"%PDF-" else "image/jpeg" if b[:3] == b"\xff\xd8\xff" else "image/png" if b[:8] == b"\x89PNG\r\n\x1a\n" else "image/webp" if b[:4] == b"RIFF" and b[8:12] == b"WEBP" else "")

@R.post("/doctor/api/file")
async def upload(req):
    uid, _ = who(req); f = busy_check(uid, 20, "file"); s = ready(uid)
    if (req.content_length or 0) > 15_000_000: raise web.HTTPRequestEntityTooLarge(15_000_000, req.content_length)
    async with parse_slots:
        data = await req.read(); mime = sniff(data); name = re.sub(r"[^\w .()\-]", "_", unquote(req.headers.get("X-Name", "")))[-60:] or "file"
        if not mime: return bad("Принимаю фото JPG, PNG, WebP и PDF.")
        f.add(who="me", kind="text", text="📎 " + name); u, _ = update(uid)
        await B.take_file(u, s, data, mime, name)
    return js({"ok": True})

@R.get("/doctor/api/blob/{k}")
async def blob(req):
    uid, _ = who(req); b = feed(uid).blobs.get(req.match_info["k"])
    if not b: raise web.HTTPNotFound()
    return give(*b)
def give(data, name, mime):
    ok = mime in ("application/pdf", "image/png", "image/jpeg", "image/webp"); from urllib.parse import quote
    return web.Response(body=data, content_type=mime if ok else "application/octet-stream", headers={"Content-Disposition": f"{'inline' if ok and mime != 'application/pdf' else 'attachment'}; filename*=UTF-8''{quote(name)}"})

@R.post("/doctor/api/country")
async def country(req):
    uid, _ = who(req); x = await body(req); B.db.user(uid, B.BONUS)
    if isinstance(x.get("country"), str) and geo.valid(x["country"]): B.db.set(uid, "country", x["country"])
    if isinstance(x.get("tz"), int) and abs(x["tz"]) <= 840: B.db.set(uid, "tz", x["tz"])
    if x.get("lang") in i18n.LANGS: B.db.set(uid, "lang", x["lang"])
    return js({"ok": True})

@R.post("/doctor/api/wipe")
async def wipe(req):
    uid, _ = who(req); drop(uid); B.S.pop(uid, None); u, c = update(uid); await B.wipe(u, c); drop(uid); return js({"ok": True})
@R.post("/doctor/api/forget")
async def forget(req):
    uid, _ = who(req); drop(uid); u, _ = update(uid); await B.legal_button(u, B.sess(uid), "dely"); drop(uid); B.db.web_out(uid); r = js({"ok": True}); cookie(r, "", 0); return r

# --- медкарта
def short(d): v = d["meta"]; return {"id": d["id"], "cat": d["cat"], "title": v.get("title") or "Запись", "date": v.get("date") or diary.day(d["ts"], "%d.%m.%Y"), "summary": v.get("summary", ""), "n": len(v.get("measurements", []))}
def series(docs):
    g = {}
    for d in sorted(docs, key=core.when):
        for m in d["meta"].get("measurements", []):
            x = re.fullmatch(r"\s*(\d+(?:[.,]\d+)?)\s*", m["value"])
            if x: g.setdefault((m["name"].strip().lower(), m["unit"].strip().lower()), {"name": m["name"], "unit": m["unit"], "ref": m["ref"], "v": []})["v"].append([time.strftime("%d.%m.%y", time.localtime(core.when(d))), float(x[1].replace(",", "."))])
    out = list(g.values())
    for x in out: x["v"] = x["v"][-12:]
    return sorted(out, key=lambda x: -len(x["v"]))[:60]
def card_uid(req):
    uid, _ = who(req); ready(uid)
    if not B.db.f or not B.db.user(uid)["card_consent"]: raise web.HTTPNotFound()
    return uid

@R.get("/doctor/api/card")
async def card(req):
    uid, _ = who(req); ready(uid); a = B.db.user(uid)
    if not B.db.f: return bad("Медкарта пока не подключена.")
    if not a["card_consent"]: return js({"open": False, "plan": B.plan(uid), "text": B.CARD_T.split("\n\n")[1]})
    docs = await asyncio.to_thread(B.db.docs, uid)
    return js({"open": True, "plan": B.plan(uid), "cats": {k: v.split(" ", 1)[1] for k, v in CATS.items()}, "docs": [short(d) for d in docs], "trends": series(docs),
        "attention": [x for d in docs[:8] for x in d["meta"].get("attention", [])][:12], "meds": list(dict.fromkeys(q for d in docs for q in d["meta"].get("meds", [])))[:40]})

@R.post("/doctor/api/card")
async def card_act(req):
    uid, _ = who(req); ready(uid); busy_check(uid); x = await body(req); act = x.get("act"); s = B.sess(uid)
    if act == "open":
        if not B.plan(uid): return bad("Медкарта входит в подписку.")
        B.db.open_card(uid); return js({"ok": True})
    uid = card_uid(req)
    if act == "profile":
        B.db.choose(uid, int(x["id"])); s.clear(); feed(uid).items.clear()
    elif act == "add":
        n = re.sub(r"\s+", " ", str(x.get("name", ""))).strip()[:40]
        if not n: return bad("Напишите имя, например: Мама.")
        if B.plan(uid) != "pro": return bad("Карты близких входят в подписку Про.")
        if len(B.db.profiles(uid)) >= 6: return bad("Можно вести до 6 профилей.")
        B.db.add_profile(uid, n, False); s.clear(); feed(uid).items.clear()
    elif act == "autosave": B.db.set(uid, "autosave", 1 if x.get("on") else 0)
    elif act == "del": B.db.del_doc(uid, int(x["id"]))
    elif act == "delall": B.db.del_card(uid); s.clear(); feed(uid).items.clear()
    else: return bad("Не понял запрос.")
    return js({"ok": True})

@R.get("/doctor/api/card/{id:\\d+}")
async def card_doc(req):
    uid = card_uid(req); d = await asyncio.to_thread(B.db.doc, uid, int(req.match_info["id"]))
    if not d: raise web.HTTPNotFound()
    return js({**short(d), "m": d["meta"].get("measurements", []), "report": core.to_html(d["report"]), "files": [f["name"] for f in d["files"]]})
@R.get("/doctor/api/card/{id:\\d+}/file/{i:\\d+}")
async def card_file(req):
    import base64
    uid = card_uid(req); d = await asyncio.to_thread(B.db.doc, uid, int(req.match_info["id"])); i = int(req.match_info["i"])
    if not d or i >= len(d["files"]): raise web.HTTPNotFound()
    data = base64.b64decode(d["files"][i]["data"]); return give(data, d["files"][i]["name"], sniff(data))
@R.get("/doctor/api/card/pdf")
async def card_pdf(req):
    uid = card_uid(req); docs = B.db.docs(uid)
    if not docs: return bad("Карта пока пустая.")
    return give(await asyncio.to_thread(core.card_pdf, dict(B.db.profiles(uid)).get(B.db.user(uid)["profile"], "Я"), docs, B.NAME), "medkarta.pdf", "application/pdf")

# --- дневник и напоминания
@R.get("/doctor/api/diary")
async def diary_get(req):
    uid, _ = who(req); ready(uid)
    if not B.db.f: return bad("Дневник пока не подключён.")
    if not B.db.user(uid)["diary_consent"]: return js({"open": False, "text": B.DIARY_T.split("\n\n")[1]})
    return js({"open": True, "ask": diary.ASK, "rows": [{"k": r["k"], "v": r["v"], "n": r["n"], "d": diary.day(r["ts"], "%d.%m"), "t": diary.day(r["ts"], "%d.%m %H:%M"), "s": diary.show(r["k"], r["v"])} for r in B.db.diary(uid)]})
@R.post("/doctor/api/diary")
async def diary_post(req):
    uid, _ = who(req); ready(uid); busy_check(uid); x = await body(req); act = x.get("act")
    if act == "open": B.db.set(uid, "diary_consent", int(time.time())); return js({"ok": True})
    if not B.db.f or not B.db.user(uid)["diary_consent"]: return bad("Сначала откройте дневник.")
    if act == "add":
        k = x["k"]
        if k not in diary.KINDS: return bad("Нет такого показателя.")
        r = diary.parse(k, str(x.get("text", ""))[:200])
        if not r: return bad("Не понял цифры, ничего не записал. " + diary.ASK[k])
        B.db.diary_add(uid, k, *r); return js({"ok": True, "saved": diary.show(k, r[0]), "warn": core.sos_fit(diary.alarm(k, r[0]), "" if i18n.en() else B.country(uid))})
    if act == "pop": B.db.diary_pop(uid)
    elif act == "clear": B.db.diary_clear(uid)
    else: return bad("Не понял запрос.")
    return js({"ok": True})
@R.get("/doctor/api/diary/pdf")
async def diary_pdf(req):
    uid, _ = who(req); ready(uid); rows = B.db.diary(uid) if B.db.f else []
    if not rows: return bad("Дневник пока пустой.")
    return give(await asyncio.to_thread(diary.pdf, rows, B.NAME), "dnevnik.pdf", "application/pdf")

@R.get("/doctor/api/remind")
async def rem_get(req):
    uid, _ = who(req); ready(uid)
    return js({"list": [{"g": r["g"], "t": r["t"] or "Спросить о самочувствии, " + diary.day(r["due"], "%d.%m.%Y")} for r in (B.db.reminders(uid) if B.db.f else [])]})
@R.post("/doctor/api/remind")
async def rem_post(req):
    from datetime import datetime
    uid, _ = who(req); ready(uid); busy_check(uid); x = await body(req); act = x.get("act")
    if not B.db.f: return bad("Напоминания пока не подключены.")
    if act == "del": B.db.remind_del(uid, str(x["g"])); return js({"ok": True})
    if len(B.db.reminders(uid)) >= 30: return bad("Напоминаний уже 30. Удалите лишние.")
    if act == "check" and x.get("days") in (7, 30, 90): B.db.remind(uid, x["days"]); return js({"ok": True, "text": "Напомню в Telegram."})
    now = datetime.now(i18n.tz()); r = visit.parse(str(x.get("text", ""))[:200], now); due = visit.when(r[0], r[1], now) if r else []
    if not due: return bad("Не понял дату, или она уже прошла. Напишите так: 15 января в 10:30 кардиолог.")
    B.db.visit_add(uid, f"{visit.label(r[0], r[1])}: {r[2]}", [d.timestamp() for d in due])
    return js({"ok": True, "text": ("Напомню в Telegram " if uid < B.db.WEB else "Напоминание появится здесь, в беседе, ") + " и ".join(diary.day(d.timestamp(), "%d.%m в %H:%M") for d in due) + ". Время: " + i18n.zone_label()})

# --- оплата
@R.post("/doctor/api/pay")
async def pay_new(req):
    uid, _ = who(req); ready(uid); busy_check(uid, 10, "pay"); x = await body(req); item, prov = x["item"], x["by"]
    if prov == "stars" and item in pay.ITEMS:                 # окно внутри Telegram
        try: oid, f = pay.stars_order(B.db, uid, item); return js({"id": oid, "url": await TG.create_invoice_link(**f)})
        except Exception as e: log.error("web stars: %s", type(e).__name__); return bad("Не удалось создать счёт. Звёзды не списаны, попробуйте позже.", 502)
    if x.get("tg") and not pay.TG_ALL: return bad("В Telegram оплата только звёздами.")
    if item not in pay.ITEMS or not {"yoo": pay.yoo_on, "crypto": pay.crypto_on}.get(prov, lambda: False)(): return bad("Этот способ сейчас недоступен.")
    try: oid, url = await pay.create(B.db, uid, item, prov, "https://t.me/" + TG.username if x.get("tg") else URL + "/app#balance")
    except Exception as e: log.error("web pay %s: %s", prov, type(e).__name__); return bad("Не удалось создать счёт. Деньги не списаны, попробуйте позже.", 502)
    return js({"id": oid, "url": url})
@R.get("/doctor/api/pay/{id}")
async def pay_state(req):
    uid, _ = who(req); o = B.db.order(req.match_info["id"])
    if not o or o["uid"] != uid: raise web.HTTPNotFound()
    try: r = await pay.check(B.db, o["id"])
    except Exception as e: log.error("web pay check: %s", type(e).__name__); r = "pending"
    if r == "paid_now":
        try: await B.paid_note(TG, o)
        except Exception as e: log.error("web paid note: %s", type(e).__name__)
    return js({"state": "paid" if r == "paid_now" else r})

# --- страницы
FILES = {"app.css": HERE / "web/app.css", "manifest.json": HERE / "web/manifest.json", "icon-192.png": HERE / "web/icon-192.png", "icon-512.png": HERE / "web/icon-512.png",
         **{n: SITE / n for n in ("robot.webp", "head.webp", "unbounded-cyrillic.woff2", "unbounded-latin.woff2", "golos-text-cyrillic.woff2", "golos-text-latin.woff2")}}
def csp_for(s):
    h = " ".join("'sha256-" + base64.b64encode(hashlib.sha256(x.encode()).digest()).decode() + "'" for x in re.findall(r"<script>(.*?)</script>", s, re.S)) or "'none'"
    p = f"default-src 'none'; script-src {h}; style-src 'unsafe-inline'; img-src 'self' data:; font-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    return seo.policy(p) if seo.METRIKA and seo.SCRIPT in s else p
def landing():
    """Рекламная страница: пути к картинкам, вход в кабинет, разрешение только для собственного скрипта."""
    out = {}
    for L, f, path in (("ru", "index.html", "/"), ("en", "en.html", "/en")):
        s = place.fix((SITE / f).read_text("utf-8")); en_ = L == "en"
        s = re.sub(r"(url\(|src=\"|href=\")((?:unbounded|golos-text)-\w+\.woff2|robot\.webp|head\.webp|icon\.png)", lambda m: m[1] + "/doctor/" + m[2].replace("icon.png", "icon-192.png"), s)
        base = "/" if OWN else "/doctor/"; two = ("Sign in", "Русский", base + "?l=ru") if en_ else ("Войти", "English", base + "en?l=en")
        s = s.replace("<!--LOGIN-->", f'<a style="display:block" href="{two[2]}">{two[1]}</a><a style="display:block" href="/doctor/app?l={L}">{two[0]}</a>')
        bot_ = re.search(r'https://t\.me/[^"]+', s)[0]; s = re.sub(r'https://t\.me/[^"]+', f"/doctor/app?l={L}#new", s)
        s = s.replace("<!--WEB-->", '<p style="margin:14px 0 0"><a style="color:inherit" href="%s">%s</a></p>' % (bot_, "Or use the Telegram bot" if en_ else "Или воспользуйтесь ботом в Telegram"))
        s = s.replace("<!--ART-->", "" if en_ else f'<section class="band"><div class="in"><h2>Полезные статьи</h2>{seo.links("/articles" if OWN else "/doctor/articles")}</div></section>')
        if not en_: s = seo.privacy(s).replace("</body>", seo.counter() + "</body>")
        t = re.search(r"<title>(.*?)</title>", s)[1]; d = re.search(r'<meta name="description" content="(.*?)">', s)[1]
        s = re.sub(r'<meta name="claude:search"[^>]*>\n?', "", s).replace("<!--HEAD-->", (f'<link rel="canonical" href="{ROOT}{path}"><link rel="alternate" hreflang="ru" href="{ROOT}/"><link rel="alternate" hreflang="en" href="{ROOT}/en"><link rel="alternate" hreflang="x-default" href="{ROOT}/en">' if OWN else "")
            + f'<meta property="og:title" content="{t}"><meta property="og:description" content="{d}"><meta property="og:type" content="website"><meta property="og:image" content="{ROOT}/doctor/icon-512.png"><meta name="theme-color" content="#06202c">' + seo.metas())
        out[L] = (s, csp_for(s))
    return out
LAND = landing()
ARTS = {k: (v, csp_for(v)) for k, v in seo.pages(ROOT, OWN).items()}
def show(req, L):
    s, csp = LAND[L]; x = web.Response(text=s, content_type="text/html", headers={"Cache-Control": "no-cache", "Vary": "Cookie, Accept-Language", "X-Csp": csp})
    if req.query.get("l") in i18n.LANGS: x.set_cookie("dl", req.query["l"], max_age=LIFE, path="/", secure=not URL.startswith("http://"), samesite="Lax")
    return x
@R.get("/doctor")
async def bare(req): raise web.HTTPFound("/" if OWN else "/doctor/")
@R.get("/")
@R.get("/doctor/")
async def root(req):
    a = req.headers.get("Accept-Language", "").lower(); pick = req.query.get("l") or req.cookies.get("dl")
    if pick != "ru" and (pick == "en" or (a and not re.search(r"\b(ru|uk|be|kk)\b", a))): raise web.HTTPFound("/en" if OWN else "/doctor/en")
    return show(req, "ru")
@R.get("/en")
@R.get("/doctor/en")
async def root_en(req): return show(req, "en")
@R.get("/articles")
@R.get("/articles/{slug}")
@R.get("/doctor/articles")
@R.get("/doctor/articles/{slug}")
async def article(req):
    x = ARTS.get(req.match_info.get("slug", ""))
    if not x: raise web.HTTPNotFound()
    return web.Response(text=x[0], content_type="text/html", headers={"Cache-Control": "no-cache", "X-Csp": x[1]})
@R.get("/robots.txt")
async def robots(req): return web.Response(text=f"User-agent: *\nDisallow: /doctor/app\nDisallow: /doctor/api/\nSitemap: {ROOT}/sitemap.xml\n" if OWN else "User-agent: *\nDisallow: /\n")
@R.get("/sitemap.xml")
async def sitemap(req): return web.Response(text=f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>{ROOT}/</loc></url><url><loc>{ROOT}/en</loc></url>' + "".join(f"<url><loc>{ROOT}/articles{'/' + k if k else k}</loc></url>" for k in ARTS) + "</urlset>", content_type="application/xml")
@R.get("/favicon.ico")
async def favicon(req): return web.FileResponse(HERE / "web/icon-192.png", headers={"Content-Type": "image/png"})

@R.get("/doctor/app")
async def page(req):
    L = page_lang(req); r = web.Response(text=APP[L]["app.html"].replace("<html ", "<html data-ya " if ya_on() else "<html "), content_type="text/html", headers={"Cache-Control": "no-cache, private"})
    if req.query.get("l") in i18n.LANGS: r.set_cookie("dl", L, max_age=LIFE, path="/", secure=not URL.startswith("http://"), samesite="Lax")
    return r
@R.get("/doctor/app.js")
async def script(req): return web.Response(text=APP[page_lang(req)]["app.js"], content_type="text/javascript", charset="utf-8", headers={"Cache-Control": "no-cache, private", "Vary": "Cookie, Accept-Language"})
def page_lang(req):
    """Язык страницы: выбор в адресе, язык вошедшего человека, прошлый выбор, язык браузера."""
    t = req.cookies.get("dp", ""); s = B.db.web_get(h(t)) if len(t) > 30 else None; own = B.db.prefs(s["uid"]).get("lang") if s else ""
    a = req.headers.get("Accept-Language", "").lower()
    return next((x for x in (own, req.query.get("l"), req.cookies.get("dl")) if x in i18n.LANGS), "ru" if not a or re.search(r"\b(ru|uk|be|kk)\b", a) else "en")
def translate_app():
    """Английский кабинет собирается из русского: переводятся только тексты в кавычках."""
    import re as r_
    js_, page_ = (HERE / "web/app.js").read_text("utf-8"), (HERE / "web/app.html").read_text("utf-8"); cy = r_.compile("[А-Яа-яЁё]")
    one = lambda m: "'" + i18n.tr(m[1], "en", "").replace("'", "\\'") + "'" if cy.search(m[1]) else m[0]
    out = r_.sub(r"/\*.*?\*/", "", js_, flags=r_.S); out = r_.sub(r"'((?:[^'\\\n]|\\.)*)'", one, out)
    out = r_.sub(r"`((?:[^`\\]|\\.)*)`", lambda m: "`" + i18n.tr(m[1], "en", "") + "`" if cy.search(m[1]) else m[0], out)
    out = out.replace("['card','Medical record']", "['card','Records']").replace("const LNG='ru'", "const LNG='en'").replace("String(x).replace('.',',')", "String(x)").replace(".toFixed(2).replace('.',',')", ".toFixed(2)")
    return {"ru": {"app.js": js_, "app.html": page_}, "en": {"app.js": out.replace("?start=web", "?start=web_en"), "app.html": i18n.tr(page_, "en", "").replace('lang="ru"', 'lang="en"')}}
APP = translate_app()
@R.get("/doctor/{f}")
async def static(req):
    p = FILES.get(req.match_info["f"])
    if not p: raise web.HTTPNotFound()
    kind = {".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".json": "application/manifest+json", ".png": "image/png", ".webp": "image/webp", ".woff2": "font/woff2"}[p.suffix]
    return web.FileResponse(p, headers={"Content-Type": kind, "Cache-Control": "public, max-age=2592000" if p.suffix in (".woff2", ".webp", ".png") else "no-cache"})

def app():
    a = web.Application(middlewares=[guard], client_max_size=15_500_000); a.add_routes(R); return a
def clean():
    """Лента живёт столько же, сколько беседа в памяти бота."""
    for uid in [k for k, f in W.items() if k not in B.S and not f.tasks]: W.pop(uid, None)
async def start(mod, tg, port):
    global B, TG
    B, TG = mod, tg; r = web.AppRunner(app(), access_log=None); await r.setup(); await web.TCPSite(r, "127.0.0.1", port).start(); log.info("web on"); return r
