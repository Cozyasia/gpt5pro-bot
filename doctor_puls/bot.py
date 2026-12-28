import asyncio, base64, hashlib, io, json, logging, os, sys, time
from collections import Counter
from datetime import datetime
from pathlib import Path
from openai import AsyncOpenAI
from telegram import (BotCommand, CopyTextButton, InlineKeyboardButton as B, InlineKeyboardMarkup as KB,
                      InputFile, InputProfilePhotoStatic, KeyboardButton, MenuButtonWebApp, ReplyKeyboardMarkup, Update, WebAppInfo)
from telegram.constants import ChatAction
from telegram.ext import (Application, CallbackQueryHandler, CommandHandler, ExtBot, MessageHandler, PreCheckoutQueryHandler, filters)
from telegram.request import HTTPXRequest
import core, diary, geo, i18n, legal, pay, place, thai, visit, web
from remote import RemoteStore, StoreDown
from store import CATS, NoCredits, Store

env = os.environ.get
NAME = env("BOT_NAME", "Доктор Пульс")
MODEL = env("OPENAI_MODEL", "gpt-6.3-astra")            # заключения
MODEL_CHAT = env("OPENAI_MODEL_CHAT", "gpt-6.2-sol")    # опрос и вопросы
MODEL_EXTRACT = env("OPENAI_MODEL_EXTRACT", "gpt-6.1-terra")  # данные для медкарты
MODEL_CHECK = env("OPENAI_MODEL_CHECK", "gpt-6.2-sol")  # вторая проверка
MODEL_STT = env("OPENAI_MODEL_STT", "gpt-transcribe")   # голосовые
BASE = env("OPENAI_BASE_URL") or None
OPEN = env("OPEN_ACCESS", "0") == "1"
OWNER = int(env("OWNER_ID") or 0)
ALLOWED = {int(x) for x in env("ALLOWED_IDS", "").replace(" ", "").split(",") if x}
USER_LIMIT, TOTAL_LIMIT = int(env("DAILY_LIMIT", "30")), int(env("TOTAL_DAILY_LIMIT", "300"))
PRICE, BONUS = int(env("REPORT_CREDITS", "50")), int(env("WELCOME_CREDITS", "50"))
TTL = int(env("SESSION_HOURS", "3")) * 3600
SUPPORT = env("SUPPORT_USERNAME", "")
HERE = Path(__file__).parent
PROMPT = (HERE / "prompt.txt").read_text("utf-8").replace("{bot_name}", NAME) + "\n\nДокумент на другом языке: читай его в оригинале, отвечай по-русски, названия показателей переводи. Год в тайских документах часто буддийский, он на 543 больше: 2569 это 2026. Пиши обычный год."
CHAT_MODE = "\n\nСЕЙЧАС: режим беседы. Заключение бот пока не просит. Если человек просит заключение или разбор документов, ответь одной фразой и поставь [[ГОТОВО]]. Опасный признак: отвечай сразу и полностью. Если прислали снимок, не отказывайся: скажи, что это за снимок и сторона, спроси одно самое важное, если этого не хватает (где болит, была ли травма), предложи подробный разбор с увеличением и поставь [[ГОТОВО]]."
REPORT_MODE = "\n\nСЕЙЧАС: бот просит заключение. Дай его по имеющимся данным."
QUICK_MODE = """

СЕЙЧАС: быстрая расшифровка. План заключения выше не используй, вопросов не задавай. Начни со строки [[РАЗБОР]] и дай коротко:
**Что это** какой документ и дата.
**Простыми словами** главный вывод в 1-3 предложениях.
**Что отличается от нормы** каждый такой показатель: значение, норма из бланка, что он показывает и о чём это может говорить. Если всё в пределах, так и скажи.
**Остальное** одной строкой, что в норме.
**Что дальше** насколько срочно, к какому врачу, 2-3 вопроса ему.
Препараты не называй. Если это снимок, а не бланк: скажи в двух фразах, что видно, и предложи глубокую расшифровку. Опасный результат или признак ставь первой строкой."""
PREP_MODE = """

СЕЙЧАС: подготовка к визиту к врачу. План заключения выше не используй. Начни со строки [[РАЗБОР]] и составь лист на одну страницу, который человек покажет врачу. Пиши от первого лица человека, только факты из его данных:
**К кому и зачем** врач и цель визита одной фразой.
**Жалобы** что, с какого времени, как меняется, что помогает.
**Обо мне** возраст, болезни, операции, аллергии.
**Что принимаю** лекарства и дозы, как их назвал человек или как в документах.
**Важные показатели** с датами и нормами, из дневника тоже.
**Вопросы врачу** 5-10 вопросов именно для этой специальности и этой ситуации, от самого важного.
**Что взять с собой** документы и снимки.
**Чего не знаю** что стоит вспомнить или уточнить до визита.
Своих диагнозов и препаратов не предлагай. Если есть признак, при котором нельзя ждать визита, напиши это первой строкой."""
RX_MODE = """

СЕЙЧАС: человек прислал назначения врача и просит объяснить. План заключения выше не используй. Начни со строки [[РАЗБОР]] и дай:
**Главное** есть ли что-то, что нужно уточнить у врача до приёма. Опасное сочетание или аллергию ставь первым.
**По каждому назначению** что это и для чего; как принимать, дословно как написал врач; частые побочные эффекты; когда срочно звонить врачу; кому нельзя.
**Как сочетается** между собой, с другими лекарствами и добавками человека, с алкоголем и едой; нет ли двух препаратов с одним веществом.
**Обследования и процедуры** если назначены, зачем они.
**Что спросить у врача** 2-5 вопросов.
Дозы переписывай только из назначения, свои не предлагай и замену не подбирай. Неразборчивое название или дозу не угадывай, попроси уточнить. Не советуй отменять или менять лечение: предложи связаться с врачом. Если аллергии или другие лекарства неизвестны, скажи, что без них проверка неполная."""

FOREIGN = """
Если документ не на языке, на котором ты отвечаешь, сразу после первого раздела добавь **Перевод**: полный и точный, без пропусков и добавлений. Показатели строками: название (латинское сокращение): значение, единица, норма из бланка. Диагнозы, описания снимков, назначения и рекомендации переводи целиком. Лекарства пиши латиницей как в документе, рядом действующее вещество, если уверен; дозы и схему приёма переписывай дословно, своих не предлагай. Неразборчивое не угадывай, пиши [неразборчиво]. Буквы чужого алфавита в ответ не вставляй. Если прочитать удалось не всё, скажи это первой строкой."""
QUICK_MODE += FOREIGN; REPORT_MODE += FOREIGN
def in_country(c):
    """Где человек сейчас: от этого зависят номер скорой и названия лекарств."""
    if c in ("", "ru", None): return ""
    n = geo.number(c); return f"\n\nЧеловек сейчас в стране: {geo.name(c)}. " + (f"Скорая помощь там: {n}. Других номеров не называй, даже 103 и 112." if n else "Номер скорой там ты точно не знаешь: советуй местный номер экстренной помощи, не 103.")

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)   # иначе токен попадёт в логи
logging.getLogger("fontTools").setLevel(logging.WARNING)
log = logging.getLogger("doctor")

S: dict[int, core.Session] = {}
used, day = Counter(), ""
ai = None
hello_id = ""
db: Store = None

START, UPLOAD, CARD, BAL, PDF, ABOUT = ("🩺 Начать приём", "📄 Загрузить анализы", "📁 Медкарта", "💎 Баланс", "📋 Заключение в PDF", "ℹ️ Как это работает")
PREP, RX, DIARY, REM = "📝 Подготовиться к врачу", "💊 Что назначил врач", "📓 Дневник", "⏰ Напоминания"
SITE = "🌐 Кабинет на сайте"
ANALOG = "💊 Аналог лекарства"
MENU = ReplyKeyboardMarkup([[START, UPLOAD], [PREP, RX], [CARD, DIARY], [REM, BAL], [ANALOG, ABOUT], *([[SITE]] if web.URL else [])], resize_keyboard=True)
SMALL = int(env("SMALL_CREDITS", "20"))
DRUG, DRUG_FREE = int(env("DRUG_CREDITS", "10")), 3      # поиск аналога лекарства
# вид -> цена, модель, режим, сообщение об ожидании, имя файла PDF, заголовок PDF
KINDS = {
    "deep": (PRICE, MODEL, REPORT_MODE, "🔬 Готовлю глубокую расшифровку и проверяю её второй раз. Обычно это 2-4 минуты.", "zaklyuchenie.pdf", "Заключение"),
    "quick": (SMALL, MODEL_CHAT, QUICK_MODE, "⚡ Читаю, обычно до минуты.", "rasshifrovka.pdf", "Быстрая расшифровка"),
    "prep": (SMALL, MODEL_CHAT, PREP_MODE, "📝 Составляю лист для врача, обычно до минуты.", "k_vrachu.pdf", "Лист для врача"),
    "rx": (SMALL, MODEL_CHAT, RX_MODE, "💊 Разбираю назначения, обычно до минуты.", "naznacheniya.pdf", "Разбор назначений"),
}
TASK = {"deep": "Дайте заключение по всем данным, которые уже есть.", "quick": "Быстро расшифруйте присланное.", "prep": "Составьте лист для визита к врачу.", "rx": "Объясните назначения врача."}
# До «Старт» (ABOUT_LONG): что доктор делает. Здесь: сервис и удобства. Каждая возможность названа один раз, вместе это полный список
HELLO = ("💙 Всё для здоровья семьи в одном чате\n\n"
         "👨‍👩‍👧 Медкарта на каждого близкого\nХраню результаты и показываю, что изменилось с прошлого раза (по подписке)\n\n"
         "⏰ Напоминания\nО визите к врачу: накануне и за 2 часа\n\n"
         "📓 Дневник здоровья\nДавление, сахар, температура и боль на графике\n\n"
         "🔬 Двойная проверка\nПосле глубокой расшифровки второй ИИ сверяет выводы\n\n"
         "📄 Готовый PDF\nМожно сохранить, распечатать или показать в клинике\n\n"
         "🎙 Голосовые\nГоворите, если печатать неудобно\n\n"
         f"🎁 Дарю {BONUS} кредитов на первую расшифровку. Беседа, дневник и напоминания бесплатны.\n\n"
         "Нажимая «Начать», вы подтверждаете, что вам есть 18, и принимаете Соглашение из раздела «Условия и данные».")
TERMS = ("📄 Условия и данные\n\nКоротко о главном:\n\n"
         "• На вопросы отвечает ИИ, живого врача здесь нет. Разбор это справка: он не заменяет осмотр, диагноз и назначение врача.\n"
         "• ИИ может ошибиться. Сверяйте цифры с документом, решения о лечении принимайте с врачом.\n"
         "• Решения по ответам бота принимаете вы и отвечаете за них сами.\n"
         "• Сообщения и файлы обрабатывает ИИ на зарубежных серверах, база бота тоже за рубежом. Подробности в Политике данных.\n"
         f"• Переписка стирается из бота через {TTL//3600} ч без активности или по команде /delete.\n"
         "• Медкарта и дневник хранятся в зашифрованном виде, только если вы их заведёте.\n"
         "• Документы другого человека присылайте с его согласия.\n"
         "• Если плохо прямо сейчас, звоните 103 или 112.\n\n"
         "Полные тексты по кнопкам ниже 👇")
TERMS = place.fix(TERMS)
def terms_kb(s): return kb([("📜 Соглашение", "l:offer")], [("🔒 Политика данных", "l:priv"), ("✍️ Согласие", "l:cons")], *([[("🗑 Отозвать согласие и удалить всё", "l:del")]] if s.consent else [[("🩺 Начать", "ok")]]))
ABOUT_T = ("1️⃣ Нажмите «Начать приём» и опишите, что беспокоит. Вопросы и ответы бесплатны.\n2️⃣ Пришлите анализы: фото или PDF.\n"
           f"3️⃣ Выберите разбор:\n⚡ быстрый, {SMALL} кредитов: показатели простыми словами\n🔬 глубокий, {PRICE} кредитов: возможные причины, что делать, увеличение снимков и вторая проверка\n"
           f"📝 Подготовиться к врачу, {SMALL} кредитов: лист с фактами и вопросами в PDF\n💊 Что назначил врач, {SMALL} кредитов: для чего лекарства и как сочетаются\n🌍 Документы на любом языке: перевод сразу в разборе\n💊 Аналог лекарства в любой стране: первые 3 поиска бесплатно, дальше по {DRUG} кредитов\n"
           "📓 Дневник бесплатно: давление, сахар, температура, боль и графики\n⏰ Напоминания о визитах бесплатно\n🎙 Можно говорить голосом\n📁 Медкарта: Плюс на одного человека, Про на всю семью. Запоминаю анализы и сравниваю новые с прошлыми\n\nПри сбое кредиты возвращаются.\n\n" + core.NOTE)
CARD_T = ("📁 Медкарта\n\nЗдесь хранятся оригиналы, разборы, показатели и назначения. Данные зашифрованы и лежат на сервере бота, он может быть за рубежом. "
          "При новом заключении прошлые показатели передаются ИИ для сравнения. Удалить карту можно в любой момент.\n\nСоздать её?")

CARD_T = place.fix(CARD_T)
def kb(*rows): return KB([[B(t, callback_data=d) for t, d in r] for r in rows])
BACK = [("⬅️ К карте", "card")]

def sess(uid):
    s = S.setdefault(uid, core.Session()); s.seen = time.time(); return s
def agreed(uid, s):
    """Согласие с условиями помним в базе: не спрашиваем заново после паузы или перезапуска."""
    if not s.consent and db.user(uid, BONUS)["terms"] == legal.VER: s.consent = True
def country(uid): return db.prefs(uid).get("country") or ""
def lang(uid): return db.prefs(uid).get("lang") or "ru"
def plan(uid): return "pro" if uid == OWNER else db.plan(uid)

async def allowed(u: Update, code=""):
    uid = u.effective_user.id
    if u.effective_chat.type != "private": return False
    p = db.prefs(uid); i18n.enter({**p, "lang": code} if code else p)
    if OPEN or uid == OWNER or uid in ALLOWED: return True
    await u.effective_message.reply_text(f"Идёт закрытый тест. Ваш ID: {uid}. Передайте его владельцу бота.")
    return False

ASK_LANG = True
async def lang_menu(m): await m.reply_text("🌐 Выберите язык\nChoose your language", reply_markup=kb([(v, "lang:" + k) for k, v in i18n.LANGS.items()]))
async def menu_button(u):
    bot = u.get_bot() if hasattr(u, "get_bot") else None; uid = u.effective_user.id
    if web.URL and bot and not isinstance(u.effective_message, web.Msg):
        try: await bot.set_chat_menu_button(chat_id=uid, menu_button=MenuButtonWebApp(i18n.tr("Кабинет"), WebAppInfo(web.URL + "/app")))
        except Exception as e: log.warning("menu button: %s", type(e).__name__)
async def set_lang(u, code):
    uid, m = u.effective_user.id, u.effective_message
    db.user(uid, BONUS); db.set(uid, "lang", code); i18n.enter(db.prefs(uid))
    await menu_button(u)
    s = sess(uid); agreed(uid, s)
    if s.consent: await m.reply_text("✅ Язык: русский" if code == "ru" else "✅ Language: English", reply_markup=MENU)
    else: await ask_consent(u)
async def cmd_lang(u, c):
    if await allowed(u): await lang_menu(u.effective_message)

async def ask_consent(u):
    global hello_id
    if ASK_LANG and not db.prefs(u.effective_user.id).get("lang"): await lang_menu(u.effective_message); return
    m, k = u.effective_message, kb([("🩺 Начать", "ok")], [("📄 Условия и данные", "terms")])
    try:                                     # повторно шлём уже загруженную в Telegram картинку: быстрее и надёжнее
        sent = await m.reply_photo(hello_id or (HERE / "assets/welcome.png").read_bytes(), caption=HELLO, reply_markup=k)
        if sent.photo: hello_id = sent.photo[-1].file_id
    except Exception as e:
        log.warning("welcome: %s", type(e).__name__); hello_id = ""; await m.reply_text(HELLO, reply_markup=k)

async def ready(u):
    if not await allowed(u): return None
    s = sess(u.effective_user.id); agreed(u.effective_user.id, s)
    if not s.consent: await ask_consent(u); return None
    return s

async def start(u, c):
    src, _, code = "".join(getattr(c, "args", None) or [])[:20].partition("_"); uid = u.effective_user.id   # site, site_en, web, web_en
    code = code if code in i18n.LANGS and not db.prefs(uid).get("lang") else ""                             # выбранный человеком язык не меняем
    if not await allowed(u, code): return
    if code: db.user(uid, BONUS); db.set(uid, "lang", code); await menu_button(u); i18n.enter(db.prefs(uid))
    if web.URL and src == "web":                             # пришёл с сайта за входом
        if await ready(u): await site(u)
        return
    await ask_consent(u)

def take_limit(uid):
    global day
    today = time.strftime("%Y-%m-%d")
    if today != day: used.clear(); day = today
    if used["all"] >= TOTAL_LIMIT or (used[uid] >= USER_LIMIT and uid != OWNER): return False
    used[uid] += 1; used["all"] += 1; return True

async def typing(bot, chat):
    while True:
        try: await bot.send_chat_action(chat, ChatAction.TYPING)
        except Exception: pass
        await asyncio.sleep(4.5)

async def ask_ai(model, messages, limit, **extra):
    if not BASE: extra["store"] = False
    r = await ai.chat.completions.create(model=model, max_completion_tokens=limit, messages=messages, **extra)
    raw = (r.choices[0].message.content or "").strip(); us = getattr(r, "usage", None)
    if us: log.info("tokens model=%s in=%s out=%s", model, us.prompt_tokens, us.completion_tokens)   # только числа, без текста
    if not raw: raise RuntimeError("empty answer")
    return raw

def history_from_card(uid):
    u = db.user(uid)
    if not (db.f and u["card_consent"] and plan(uid)): return ""
    docs = db.docs(uid); t = core.trends(docs)
    last = "\n".join(f"{d['meta'].get('date','')} {d['meta'].get('title','')}: {d['meta'].get('summary','')}" for d in docs[:6])
    return ("Из медкарты выбранного профиля. Сравни с новыми данными, если это тот же человек.\n" + last + "\n" + "\n".join(t[:40]))[:7000] if docs else ""

def known(uid):
    """Что бот уже знает о человеке: медкарта и дневник, если он их завёл."""
    d = diary.for_ai(db.diary(uid)) if db.f and db.user(uid)["diary_consent"] else ""
    return "\n\n".join(x for x in (history_from_card(uid), d) if x)

async def zoom(s, files, question):
    """Снимки из новых и прошлых сообщений: вырезать и увеличить. Сбой не мешает заключению."""
    imgs = [p for m in s.history if m["role"] == "user" for p in m["content"] if p["type"] == "image_url"] + [p for p in files if p["type"] == "image_url"]
    out = []
    async def find(im, task):
        raw = await ask_ai(MODEL_EXTRACT, [{"role": "system", "content": core.LOCATE}, {"role": "user", "content": [core.image_part(await asyncio.to_thread(core.jpeg, im)), {"type": "text", "text": task}]}], 3000, response_format={"type": "json_object"})
        return core.parse_regions(raw, 4)
    for p in imgs[-4:]:
        key = hash(p["image_url"]["url"])
        if key in s.zoomed: continue
        try:
            im = await asyncio.to_thread(core.part_image, p)
            kind, what, areas = await find(im, core.FIND_SCAN)
            s.zoomed.add(key)
            if kind != "scan": continue
            for name, box in areas[:3] or [("снимок", [0, 0, 1000, 1000])]:
                scan = await asyncio.to_thread(core.crop, im, box)
                if scan is None: continue
                out += [{"type": "text", "text": f"Снимок вырезан из фото: {what or name}"}, core.image_part(await asyncio.to_thread(core.jpeg, scan))]
                _, _, detail = await find(scan, core.FIND_DETAIL + " Вопрос: " + question[:600])
                for n, b in detail:
                    z = await asyncio.to_thread(core.crop, scan, b, 0.04, 1800, core.is_bones(what))
                    if z is not None: out += [{"type": "text", "text": f"Увеличено{', контраст усилен' if core.is_bones(what) else ''}: {n}"}, core.image_part(await asyncio.to_thread(core.jpeg, z))]
        except Exception as e: log.error("zoom: %s", type(e).__name__)
        if len(out) >= 24: break
    log.info("zoom images=%d crops=%d", len(imgs), len(out) // 2)
    return out

async def think(u, c, s, text, kind=""):
    m, uid = u.effective_message, u.effective_user.id
    if core.is_crisis(text): await m.reply_text(core.CRISIS)
    elif core.is_danger(text): await m.reply_text(core.URGENT)
    if s.busy: await m.reply_text("Ещё думаю над прошлым сообщением. Подождите немного."); return
    price, model, mode, wait, fname, title = KINDS.get(kind, (0, MODEL_CHAT, CHAT_MODE, "", "", ""))
    hid = None
    if kind and uid != OWNER:
        try: hid = db.hold(uid, price)
        except NoCredits: await shop(u, f"Не хватает кредитов: нужно {price}."); return
    if not take_limit(uid):
        if hid: db.settle(hid, False)
        await m.reply_text("На сегодня лимит исчерпан. Если состояние ухудшается, обратитесь к врачу или звоните 103."); return
    s.busy = True
    files, s.pending = s.pending, []
    t = asyncio.create_task(typing(c.bot, m.chat_id)); done = is_report = False
    try:
        crops, extra = [], known(uid) if kind and kind != "quick" else ""
        if kind: await m.reply_text(wait)
        here = in_country(country(uid))
        if kind == "deep":
            said = " ".join(p["text"] for h in s.history[-12:] if h["role"] == "user" for p in h["content"] if p["type"] == "text")
            crops = await zoom(s, files, said + " " + " ".join(p["text"] for p in files if p["type"] == "text"))
        msg = {"role": "user", "content": files + crops + ([{"type": "text", "text": extra}] if extra else []) + [{"type": "text", "text": text}]}
        raw = await ask_ai(model, [{"role": "system", "content": PROMPT + mode + here + i18n.ai()}] + s.history[-30:] + [msg], 12000 if kind in ("deep", "quick") else 7000 if kind else 5000)
        if kind == "deep":
            try: raw = core.apply_check(raw, await ask_ai(MODEL_CHECK, [{"role": "system", "content": core.CHECK + here + i18n.ai_json()}] + s.history[-30:] + [msg, {"role": "assistant", "content": raw}, {"role": "user", "content": "Проверьте это заключение по данным выше. Верните JSON."}], 6000, response_format={"type": "json_object"}))
            except Exception as e: log.error("check: %s", type(e).__name__); raw += "\n\n**🔬 Вторая проверка** не выполнилась: сервис не ответил. Сверьте цифры с бланком сами."
        if S.get(uid) is not s or not s.consent: return     # данные удалили, пока шёл ответ
        s.history += [msg, {"role": "assistant", "content": raw}]
        s.patient = core.patient(raw) or s.patient
        body, is_report = core.parse_answer(raw, kind not in ("rx", "prep")); is_report = is_report or bool(kind)
        if is_report: s.report, s.saved, s.kind = body, False, kind or "deep"
        s.new = not is_report
        if kind in ("prep", "rx"): s.wait = ""
        k = after_report(kind) if is_report else choose() if "[[ГОТОВО]]" in raw or len(s.history) >= 6 else None
        parts = core.chunks(body)
        for i, p in enumerate(parts): await m.reply_text(core.to_html(p), parse_mode="HTML", reply_markup=k if i == len(parts) - 1 else None)
        done = True
    except Exception as e:                       # без автоповтора: он тратит деньги второй раз
        log.error("AI error: %s", type(e).__name__)
        s.pending = files + s.pending
        await m.reply_text("Не получилось ответить: сервис ИИ недоступен." + (" Кредиты вернулись на баланс." if hid else "") +
                           " Попробуйте через минуту. Если вам плохо, не ждите меня и звоните 103 или 112.")
    finally:
        t.cancel(); s.busy = False
        if hid: db.settle(hid, done)
    if done and kind == "prep": await send_pdf(u, s)
    if done and is_report and kind != "prep" and db.f and not core.is_urgent(s.report):    # в опасной ситуации карту не предлагаем
        a = db.user(uid)
        if kind in ("", "deep") and a["autosave"] and plan(uid): await save(u, s)
        elif kind in ("deep", "quick", "rx") and s.offered != (s.patient or "-") and (s.patient or not a["card_consent"]): s.offered = s.patient or "-"; await offer(u, s)

def choose(quick=True):
    return kb(*([[(f"⚡ Быстрая расшифровка · {SMALL} кр.", "quick")]] if quick else []), [(f"🔬 Глубокая расшифровка · {PRICE} кр.", "now")])

def after_report(kind):
    last = [("❓ Задать вопрос", "q"), ("🔄 Новый приём", "new")]
    if kind == "quick": return kb([(f"🔬 Глубокая расшифровка · {PRICE} кр.", "now")], [("📁 В медкарту", "save"), ("📋 PDF", "pdf")], last)
    if kind == "prep": return kb([("⏰ Напомнить", "rem"), ("❓ Задать вопрос", "q")])
    if kind == "rx": return kb([("📁 В медкарту", "save"), ("📋 PDF", "pdf")], last)
    return kb([("📁 В медкарту", "save"), ("📋 PDF", "pdf")], [("📝 Подготовиться к врачу", "goprep"), ("⏰ Напомнить", "rem")], last)

async def report(u, c, s, kind, sure=False):
    m = u.effective_message
    if kind in ("quick", "deep") and not s.pending and not s.history: await m.reply_text("Сначала опишите, что беспокоит, или пришлите анализы."); return
    if kind == "rx" and s.wait != kind and s.kind != kind and not s.pending: await ask_for(u, s, kind); return
    if s.report and s.kind == kind and not s.new and not s.pending: await m.reply_text("Это уже готово, результат выше. Добавьте новые данные или спросите, что непонятно."); return
    if kind == "deep" and not s.asked and not sure and not told(s):
        s.asked, s.wait = True, "about"; await m.reply_text(ABOUT_ME, reply_markup=kb([(f"Без ответа · {PRICE} кр.", "sure")])); return
    if s.wait == "about": s.wait = ""
    await think(u, c, s, TASK[kind], kind)

ABOUT_ME = ("Пока кредиты не списаны. Пара слов о себе сделает разбор намного точнее, можно голосом:\n\n🩻 Если это снимок: где болит, была ли травма, какая и когда, можете ли нормально двигать этим местом.\n"
            "🧪 Если анализы: возраст, пол, что беспокоит, какие лекарства принимаете.\n\nСнимок лучше прислать файлом, а не фото с экрана.")
def told(s):
    """Рассказал ли человек хоть что-то сам, кроме файлов."""
    said = [p["text"] for h in s.history if h["role"] == "user" for p in h["content"] if p["type"] == "text"] + [p["text"] for p in s.pending if p["type"] == "text"]
    return any((len(x) > 8 or core.is_danger(x)) and x not in TASK.values() and not x.startswith(("Документ пациента:", "Аналог лекарства", "(Показаны", "Снимок вырезан", "Увеличено")) for x in said)

ASK = {"prep": "📝 К какому врачу идёте и что хотите выяснить? Напишите или скажите голосом. Добавьте жалобы, лекарства и аллергии, если ещё не рассказывали. Можно прислать анализы.",
       "rx": "💊 Пришлите фото назначения или рецепта либо перечислите лекарства. Добавьте, что ещё принимаете и на что есть аллергия: так я проверю сочетания."}
def go(kind): return kb([({"prep": "📝 Составить лист", "rx": "💊 Разобрать назначения"}[kind] + f" · {SMALL} кр.", kind)])
def drug_price(uid):
    left = DRUG_FREE - db.user(uid)["drugs"]
    return 0 if uid == OWNER or left > 0 else DRUG, "для вас бесплатно" if uid == OWNER else f"бесплатно, осталось {left} из {DRUG_FREE}" if left > 0 else f"{DRUG} кредитов"
async def ask_for(u, s, kind):
    s.wait = kind
    if kind == "drug":
        uid, c = u.effective_user.id, country(u.effective_user.id); s.drug = []
        if not c: s.wait = "geo:drug"; await geo_menu(u.effective_message, "💊 Аналог лекарства\n\nВ какой стране ищем?"); return
        await u.effective_message.reply_text("💊 Аналог лекарства\n\nНапишите название и дозу или пришлите фото упаковки, где виден состав. Одно лекарство за раз.\n\nЦена поиска: " + drug_price(uid)[1] + ". Если совпадений нет, поиск не списывается.", reply_markup=kb([("🌍 Страна: " + geo.name(c, i18n.en()), "geo:drug")])); return
    await u.effective_message.reply_text(ASK[kind], reply_markup=go(kind) if kind == "prep" and s.history else None)

async def new_visit(u, s):
    s.clear()
    await u.effective_message.reply_text("Что вас беспокоит? Опишите своими словами, можно голосом: что чувствуете и когда началось.", reply_markup=MENU)

async def send_pdf(u, s):
    m = u.effective_message
    if not s.report: await m.reply_text("Заключения пока нет. Опишите жалобы или пришлите анализы."); return
    fname, title = KINDS[s.kind or "deep"][4:]
    data = await asyncio.to_thread(core.report_pdf, s.report, NAME, title)
    await m.reply_document(InputFile(io.BytesIO(data), fname), caption="Сохраните файл и покажите его врачу.")

# --- страна: номер скорой, часовой пояс, где искать лекарства
async def geo_menu(m, text="🌍 Где вы сейчас? От этого зависят номер скорой помощи и время напоминаний.", full=False):
    L, codes = i18n.en(), list(geo.C)[:None if full else geo.TOP]; b = [(geo.name(c, L, True), "geo:" + c) for c in codes]
    await m.reply_text(text, reply_markup=kb(*[b[i:i + 3] for i in range(0, len(b), 3)], *([] if full else [[("🌍 Ещё страны", "geo:more")]]), [("✏️ Другая: напишу сам", "geo:own")]))
async def geo_set(u, s, c):
    uid, m = u.effective_user.id, u.effective_message; after = s.wait == "geo:drug"; s.wait = ""
    if not c or not geo.valid(c): await m.reply_text("Не понял страну. Выберите из списка или напишите название."); return
    db.set(uid, "country", c); i18n.enter(db.prefs(uid)); n = geo.number(c)
    await m.reply_text(f"📍 Страна: {geo.name(c, i18n.en())}\n" + (f"Скорая помощь: {n}" if n else "Номер скорой узнайте заранее на месте."))
    if after: await ask_for(u, s, "drug")
async def geo_button(u, s, d):
    m = u.effective_message
    if d == "geo": s.wait = "geo:"; await geo_menu(m)
    elif d == "geo:drug": s.wait = "geo:drug"; await geo_menu(m, "В какой стране ищем?")
    elif d == "geo:more": s.wait = s.wait if s.wait.startswith("geo:") else "geo:"; await geo_menu(m, "🌍 Выберите страну", True)
    elif d == "geo:own": s.wait = s.wait if s.wait.startswith("geo:") else "geo:"; await m.reply_text("Напишите название страны.")
    else: await geo_set(u, s, d[4:])
async def thai_button(u, s, d="th:menu"):
    """Старые кнопки раздела «Таиланд», которые остались в переписке."""
    if d == "th:find": await drug(u, s)
    elif d == "th:doc": await u.effective_message.reply_text("Пришлите фото или PDF: документ на любом языке переведу и объясню.")
    else: await ask_for(u, s, "drug")

# --- напоминания
VISIT_ASK = "📅 Когда и к кому приём? Напишите или скажите голосом. Например:\n\n15 января в 10:30 кардиолог\nзавтра в 9 сдать кровь"
def visit_ask(): return VISIT_ASK + "\n\nВремя: " + i18n.zone_label()
ZONES = [[(-480, "Los Angeles"), (-300, "New York")], [(-180, "São Paulo"), (0, "London")], [(60, "Berlin"), (120, "Cairo")], [(180, "Moscow"), (240, "Dubai")], [(330, "Delhi"), (420, "Bangkok")], [(480, "Singapore"), (600, "Sydney")]]
async def tz_menu(m): await m.reply_text("🕒 Выберите часовой пояс" if not i18n.en() else "🕒 Choose your time zone (standard time)", reply_markup=kb(*[[(f"{n}, {i18n.zone_label(z).split(', ')[-1]}", f"z:{z}") for z, n in r] for r in ZONES]))
async def remind_button(u, s, d):
    m, uid = u.effective_message, u.effective_user.id
    if d == "r:visit":
        if not db.f: await m.reply_text("Напоминания пока не подключены."); return
        c = country(uid)
        if db.prefs(uid).get("tz") is None and (geo.C[c][4] if c in geo.C else bool(c) or i18n.en()): await tz_menu(m); return
        s.wait = "visit"; await m.reply_text(visit_ask(), reply_markup=kb([("🕒 " + i18n.zone_label(), "z:menu")])); return
    if d == "r:check": await m.reply_text("Когда спросить о самочувствии?", reply_markup=kb([("Через неделю", "rd:7"), ("Через месяц", "rd:30")], [("Через 3 месяца", "rd:90")])); return
    if d.startswith("r:x:"): await m.reply_text("Удалил." if db.remind_del(uid, d[4:]) else "Этого напоминания уже нет.")
    s.wait = ""; rs = db.reminders(uid) if db.f else []
    name = lambda r: r["t"] or "Самочувствие, " + diary.day(r["due"], "%d.%m")
    await m.reply_text("⏰ Напоминания\n\n" + ("\n".join("• " + name(r) for r in rs[:15]) if rs else "Пока нет. О чём напомнить?"), reply_markup=kb(
        [("📅 Приём у врача", "r:visit"), ("💙 Самочувствие", "r:check")], *[[("🗑 " + name(r)[:40], "r:x:" + r["g"])] for r in rs[:15]]))

async def visit_write(u, s, t):
    m, uid = u.effective_message, u.effective_user.id; now = datetime.now(i18n.tz()); r = visit.parse(t, now)
    dues = visit.when(r[0], r[1], now) if r else []
    if not dues: await m.reply_text("Не понял дату, или она уже прошла. " + visit_ask()); return
    s.wait = ""; w, known, who = r; text = f"{visit.label(w, known)}: {who}"
    g = db.visit_add(uid, text, [x.timestamp() for x in dues])
    await m.reply_text(f"✅ Записал: {text}\n\nНапомню: " + " и ".join(diary.day(x.timestamp(), "%d.%m в %H:%M") for x in dues) + "\nВремя: " + i18n.zone_label(),
                       reply_markup=kb([("📝 Подготовить вопросы врачу", "goprep")], [("⏰ Все напоминания", "rem"), ("🗑 Удалить", "r:x:" + g)]))

# --- дневник
DIARY_T = ("📓 Дневник\n\nЗаписывайте давление, сахар, температуру и боль, а я построю графики. Записи зашифрованы и лежат на сервере бота, он может быть за рубежом. "
           "При глубокой расшифровке и подготовке к врачу они передаются ИИ. Очистить дневник можно в любой момент.\n\nВести дневник?")

DIARY_T = place.fix(DIARY_T)
async def diary_button(u, s, d):
    m, uid = u.effective_message, u.effective_user.id; act, _, arg = d[2:].partition(":")
    if not db.f: await m.reply_text("Дневник пока не подключён."); return
    if act == "open": db.set(uid, "diary_consent", int(time.time())); act = "menu"
    if not db.user(uid)["diary_consent"]: await m.reply_text(DIARY_T, reply_markup=kb([("✅ Вести дневник", "d:open")])); return
    if act in diary.KINDS: s.wait = "d:" + act; await m.reply_text(diary.ASK[act]); return
    s.wait = ""
    if act == "pop": await m.reply_text("Последняя запись удалена." if db.diary_pop(uid) else "Записей нет.")
    elif act == "clear": await m.reply_text("Удалить все записи дневника? Восстановить их будет нельзя.", reply_markup=kb([("🗑 Да, удалить", "d:cleary"), ("Отмена", "d:menu")])); return
    elif act == "cleary": db.diary_clear(uid); await m.reply_text("Дневник очищен.")
    rows = db.diary(uid)
    if act == "chart":
        for k in [arg] if arg in diary.KINDS else diary.KINDS:
            png = await asyncio.to_thread(diary.chart_png, k, rows)
            if png: await m.reply_photo(png)
        if not rows: await m.reply_text("Пока пусто: добавьте первую запись.")
        return
    if act == "pdf":
        if not rows: await m.reply_text("Пока пусто: добавьте первую запись."); return
        await m.reply_document(InputFile(io.BytesIO(await asyncio.to_thread(diary.pdf, rows, NAME)), "dnevnik.pdf"), caption="Дневник для врача."); return
    who = dict(db.profiles(uid)).get(db.user(uid)["profile"], "")
    await m.reply_text("📓 Дневник" + (f"\n👤 {who}" if who else "") + "\n\n" + (diary.summary(rows) or "Пока пусто. Что запишем?"), reply_markup=kb(
        [("❤️ Давление", "d:bp"), ("🩸 Сахар", "d:sugar")], [("🌡 Температура", "d:temp"), ("😣 Боль", "d:pain")],
        *([[("📈 Графики", "d:chart"), ("📄 PDF для врача", "d:pdf")], [("↩️ Удалить последнюю", "d:pop"), ("🗑 Очистить", "d:clear")]] if rows else [])))

async def diary_write(u, s, k, t):
    m, uid = u.effective_message, u.effective_user.id
    if not db.f or not db.user(uid)["diary_consent"]: s.wait = ""; return
    r = diary.parse(k, t)
    if not r: await m.reply_text("Не понял цифры или они невозможные, ничего не записал. " + diary.ASK[k]); return
    s.wait = ""; db.diary_add(uid, k, *r); warn = diary.alarm(k, r[0])
    await m.reply_text(f"✅ Записал: {diary.show(k, r[0])}" + (f" ({r[1]})" if r[1] else "") + (f"\n\n{warn}" if warn else ""),
                       reply_markup=kb([("➕ Ещё", "d:" + k), ("📈 График", "d:chart:" + k)], [("📓 Дневник", "d:menu")]))

# --- медкарта
async def show_card(u):
    m, uid = u.effective_message, u.effective_user.id; a = db.user(uid)
    if not db.f: await m.reply_text("Медкарта пока не подключена."); return
    if not a["card_consent"]:
        if not plan(uid): await m.reply_text("📁 Медкарта входит в подписки Плюс и Про: хранит документы, показывает динамику и сравнивает новые анализы с прошлыми.", reply_markup=kb([("💎 Подписки", "bal")])); return
        await m.reply_text(CARD_T, reply_markup=kb([("✅ Создать и согласиться", "copen")])); return
    docs = db.docs(uid); n = lambda k: sum(d["cat"] == k for d in docs)
    who = dict(db.profiles(uid)).get(a["profile"], "Я")
    await m.reply_text(f"📁 Медкарта\n👤 {who}\n\nЗаписей: {len(docs)}" + ("" if plan(uid) else "\n\nПодписка закончилась: смотреть, выгружать и удалять можно, новые записи не добавляются."), reply_markup=kb(
        [("🧭 Сводка", "csum"), ("📈 Динамика", "ctrend")], [(f"{CATS['labs']} {n('labs')}", "cl:labs"), (f"{CATS['imaging']} {n('imaging')}", "cl:imaging")],
        [(f"{CATS['conclusion']} {n('conclusion')}", "cl:conclusion"), ("💊 Лекарства", "cmeds")], [("🕒 Всё по датам", "cl:"), ("🔎 Поиск", "cfind")],
        [("📤 PDF для врача", "cexp"), ("👥 Профили", "cprof")], [(f"🔁 Автосохранение: {'вкл' if a['autosave'] else 'выкл'}", "cauto"), ("🗑 Удалить карту", "cdel")]))

async def show_docs(u, docs, title):
    rows = [[(f"{d['meta'].get('date') or diary.day(d['ts'], '%d.%m.%Y')} · {(d['meta'].get('title') or 'Запись')[:38]}", f"cd:{d['id']}")] for d in docs[:20]]
    await u.effective_message.reply_text(title if docs else title + "\n\nПока пусто.", reply_markup=kb(*rows, BACK))

async def save(u, s):
    """Кнопка «В медкарту» и автосохранение. Чужую фамилию в открытый профиль молча не пишем."""
    m, uid = u.effective_message, u.effective_user.id; a = db.user(uid)
    if not db.f: await show_card(u); return
    if not s.report: await m.reply_text("Сохранять пока нечего."); return
    if s.saved: await m.reply_text("Это заключение уже в медкарте."); return
    now = dict(db.profiles(uid)).get(a["profile"], "")
    if not plan(uid) or not a["card_consent"] or (s.patient and not core.same_person(now, s.patient)): await offer(u, s); return
    s.saved = True; d = {"report": s.report, "files": s.files}; s.files = []
    await file_doc(m.reply_text, uid, d)

async def file_doc(send, uid, d):
    text = d["report"]
    try:
        raw = await ask_ai(MODEL_EXTRACT, [{"role": "system", "content": core.EXTRACT + i18n.ai_json()}, {"role": "user", "content": text}], 5000, response_format={"type": "json_object"})
        meta = core.clean_meta(json.loads(raw))
    except Exception as e:
        log.error("extract error: %s", type(e).__name__); meta = core.clean_meta({"title": "Приём", "category": "visit", "summary": text[:400]})
    if not db.user(uid)["card_consent"]: return
    did = await asyncio.to_thread(db.add_doc, uid, meta, text, d["files"]); who = dict(db.profiles(uid)).get(db.user(uid)["profile"], "Я")
    await send(f"✅ Сохранено в медкарту\n👤 {who}\n{meta['title'] or 'Запись'}, показателей: {len(meta['measurements'])}", reply_markup=kb([("Открыть", f"cd:{did}"), ("📁 Карта", "card")]))

CARD_NOTE = ("Записи и файлы зашифрованы и лежат на сервере бота, он может быть за рубежом. Прошлые показатели передаются ИИ для сравнения. Удалить карту можно в любой момент. "
             "Карту близкого создавайте с его согласия.")
CARD_NOTE = place.fix(CARD_NOTE)
async def offer(u, s):
    """Предложить медкарту на человека с документа. Ответ «да» здесь же даёт согласие на хранение."""
    m, uid = u.effective_message, u.effective_user.id; n = s.patient
    if any(core.same_person(x, n) for _, x in db.profiles(uid)) and db.user(uid)["card_consent"]:
        await m.reply_text(f"📁 Сохранить этот разбор в медкарту: {n}?", reply_markup=kb([("✅ Да", "mk:has"), ("Не сейчас", "mk:no")])); return
    await m.reply_text((f"📁 Создать медкарту на {n} и сохранить туда этот разбор с файлами?" if n else "📁 Создать медкарту и сохранить туда этот разбор с файлами?") +
        "\n\nПотом я смогу сравнивать новые результаты с этими и показывать динамику.\n\n" + CARD_NOTE, reply_markup=kb([("✅ Да, это я", "mk:me"), ("✅ Да, это близкий", "mk:kin")], [("Не сейчас", "mk:no")]))

async def make_card(u, s, who):
    m, uid = u.effective_message, u.effective_user.id
    if who == "no": await m.reply_text("Хорошо, не сохраняю. Передумаете: кнопка «📁 В медкарту» под разбором."); return
    if who == "retry": await resume_card(u.get_bot(), uid); return
    if who not in ("me", "kin", "has"): return
    if s.saved: await m.reply_text("Это заключение уже в медкарте."); return
    if not s.report: await m.reply_text("Этот разбор уже стёрт из памяти. Пришлите документ ещё раз."); return
    if not db.f: await m.reply_text("Медкарта пока не подключена."); return
    s.saved = True; d = {"who": who, "name": s.patient, "report": s.report, "files": s.files}; s.files = []
    await finish_card(m.reply_text, uid, d)

async def finish_card(send, uid, d):
    """Создать профиль и сохранить разбор. Не хватает подписки: черновик ждёт оплаты, потом сюда вернёт paid_note."""
    ps = db.profiles(uid); used_ = db.used_profiles(uid); name = d["name"] or ("Я" if d["who"] == "me" else "Близкий")
    pid = next((i for i, x in ps if core.same_person(x, name)), 0)
    if not pid and d["who"] == "me": pid = next((i for i, x in ps if x == "Я"), 0)
    need_pro = bool(used_ - {pid}) and pid not in used_
    have = plan(uid)
    if not have or (need_pro and have != "pro"):
        await asyncio.to_thread(db.put_draft, uid, d); I = pay.ITEMS
        rows = ([] if need_pro else [[(f"⭐ Плюс · {I['plus']['rub']} ₽", "buy:plus")]]) + [[(f"👑 Про · {I['pro']['rub']} ₽", "buy:pro")]]
        await send(("👥 Медкарта для второго человека входит в подписку Про." if need_pro else "📁 Медкарта входит в подписку.") +
                   "\n\nРазбор я отложил. Как только оплата пройдёт, сам создам карту и сохраню его. Храню черновик 2 дня.\n\n" +
                   ("" if need_pro else f"⭐ Плюс на 30 дней: {I['plus']['credits']} кредитов и медкарта на одного человека\n") + f"👑 Про на 30 дней: {I['pro']['credits']} кредитов и медкарта для всей семьи", reply_markup=kb(*rows)); return
    if not pid and len(ps) >= 6: await send("Можно вести до 6 профилей. Удалите лишнее и попробуйте снова."); return
    if not db.user(uid)["card_consent"]: db.set(uid, "card_consent", int(time.time()))
    if pid:
        db.choose(uid, pid)
        if d["who"] == "me" and d["name"] and dict(ps)[pid] == "Я": db.rename(uid, pid, d["name"])
    else:
        if d["who"] == "kin" and not ps and db.diary(uid): db.add_profile(uid, "Я")   # дневник остаётся за владельцем
        db.add_profile(uid, name, d["who"] == "me")
    await file_doc(send, uid, d)

async def card_button(u, c, s, d):
    m, uid = u.effective_message, u.effective_user.id
    async def say(t, *rows):
        ps = core.chunks(t)
        for i, p in enumerate(ps): await m.reply_text(core.to_html(p), parse_mode="HTML", reply_markup=kb(*rows, BACK) if i == len(ps) - 1 else None)
    if d == "card": await show_card(u); return
    if d == "copen":
        if db.f and plan(uid): db.open_card(uid); await show_card(u)
        return
    if not db.f or not db.user(uid)["card_consent"]: await show_card(u); return
    key, _, arg = d.partition(":"); num = int(arg) if arg.isdigit() else 0
    if key == "cl": await show_docs(u, db.docs(uid, arg if arg in CATS else ""), CATS.get(arg, "🕒 Все записи"))
    elif key == "csum":
        docs = db.docs(uid); att = [f"• {x}" for q in docs[:8] for x in q["meta"].get("attention", [])][:12]
        await say("**🧭 Сводка**\n\n" + ("**Требует внимания:**\n" + "\n".join(att) + "\n\n" if att else "") + ("**Последнее:**\n" + "\n".join(f"• {q['meta'].get('title') or 'Запись'}: {q['meta'].get('summary','')}" for q in docs[:4]) if docs else "Пока пусто."))
    elif key == "ctrend": t = core.trends(db.docs(uid)); await say("**📈 Динамика показателей**\n\n" + ("\n\n".join(t[:40]) or "Пока пусто: сохраните анализы в карту."))
    elif key == "cmeds":
        x = list(dict.fromkeys(f"• {q}" for d_ in db.docs(uid) for q in d_["meta"].get("meds", [])))
        await say("**💊 Лекарства и назначения врачей**\n\n" + ("\n".join(x[:40]) or "Пока пусто.") + "\n\nПредположения ИИ сюда не попадают.")
    elif key == "cfind": s.wait = "find"; await m.reply_text("Что найти? Напишите слово, например: ферритин.")
    elif key == "cexp":
        docs = db.docs(uid)
        if not docs: await m.reply_text("Карта пока пустая."); return
        data = await asyncio.to_thread(core.card_pdf, dict(db.profiles(uid)).get(db.user(uid)["profile"], "Я"), docs, NAME)
        await m.reply_document(InputFile(io.BytesIO(data), "medkarta.pdf"), caption="Медкарта для врача.")
    elif key == "cprof":
        cur = db.user(uid)["profile"]
        await m.reply_text("👥 Чья карта сейчас открыта", reply_markup=kb(*[[(("⭐ " if i == cur else "") + n, f"cp:{i}")] for i, n in db.profiles(uid)], [("➕ Добавить близкого", "cpadd")], BACK))
    elif key == "cp": db.choose(uid, num); s.clear(); await show_card(u)
    elif key == "cpadd":
        if plan(uid) != "pro": await m.reply_text("Профили близких входят в подписку Про.", reply_markup=kb([("💎 Подписки", "bal")]))
        elif len(db.profiles(uid)) >= 6: await m.reply_text("Можно вести до 6 профилей.")
        else: s.wait = "profile"; await m.reply_text("Как назвать профиль? Например: Мама. Фамилию не пишите.")
    elif key == "cauto": db.set(uid, "autosave", 0 if db.user(uid)["autosave"] else 1); await show_card(u)
    elif key == "cdel": await m.reply_text("Удалить всю медкарту, все профили, дневник и напоминания? Восстановить их будет нельзя.", reply_markup=kb([("🗑 Да, удалить всё", "cdely")], BACK))
    elif key == "cdely": db.del_card(uid); S.pop(uid, None); await m.reply_text("Медкарта удалена. Чтобы продолжить, нажмите /start.")
    elif key in ("cd", "cr", "co", "cx", "cxy"):
        q = db.doc(uid, num)
        if not q: await m.reply_text("Запись не найдена."); return
        if key == "cd":
            v = q["meta"]; ms = "\n".join(f"• {x['name']}: {x['value']} {x['unit']}" + (f" (норма {x['ref']})" if x["ref"] else "") for x in v["measurements"])
            await say(f"**{CATS[q['cat']]}: {v['title'] or 'Запись'}**\n{v['date']}\n\n{v['summary']}\n\n{ms}", [("🩺 Весь разбор", f"cr:{num}")] + ([("📄 Оригиналы", f"co:{num}")] if q["files"] else []), [("🗑 Удалить", f"cx:{num}")])
        elif key == "cr": await say(q["report"])
        elif key == "co":
            for f in q["files"]: await m.reply_document(InputFile(io.BytesIO(base64.b64decode(f["data"])), f["name"]))
        elif key == "cx": await m.reply_text("Удалить эту запись?", reply_markup=kb([("🗑 Да", f"cxy:{num}")], BACK))
        else: db.del_doc(uid, num); await show_card(u)

# --- оплата
async def shop(u, lead=""):
    uid = u.effective_user.id; a = db.user(uid, BONUS); p = plan(uid); I = pay.ITEMS
    till = f"\nПодписка: {p.title()}" + (f" до {diary.day(a['until'], '%d.%m.%Y')}" if uid != OWNER else "") if p else ""
    names = {"plus": "Плюс", "pro": "Про"}
    if p: till = till.replace(p.title(), names[p])
    stars = i18n.en() or not pay.TG_ALL
    head = (lead + "\n\n" if lead else "") + f"💎 Баланс: {a['credits']} кредитов{till}\nГлубокая расшифровка: {PRICE}, остальное: {SMALL}"
    if isinstance(u.effective_message, web.Msg): await u.effective_message.reply_text(head, reply_markup=kb([("💎 Пополнить", "bal")])); return     # на сайте цены на своём экране
    cost = lambda k: (f"{I[k]['rub']} ₽ или " if not stars else "") + f"{I[k]['stars']} ⭐"
    tag = lambda k: f"{I[k]['rub']} ₽" if not stars else f"{I[k]['stars']} ⭐"
    await u.effective_message.reply_text(head + f"\n\n💙 Плюс, {cost('plus')} на 30 дней: {I['plus']['credits']} кредитов, медкарта, динамика показателей\n"
        f"👑 Про, {cost('pro')} на 30 дней: {I['pro']['credits']} кредитов, медкарта для всей семьи\n\nКредиты не сгорают. Автосписаний нет.\n⭐ это звёзды Telegram. Если их не хватает, Telegram предложит докупить при оплате.",
        reply_markup=kb([(f"💙 Плюс · {tag('plus')}", "buy:plus"), (f"👑 Про · {tag('pro')}", "buy:pro")], *[[(f"🪙 {I[k]['title']} · {tag(k)}", f"buy:{k}")] for k in ("c100", "c300", "c1000")]))

async def stars_invoice(m, uid, item, bot):
    oid, f = pay.stars_order(db, uid, item)
    try: await bot.send_invoice(uid, **f)
    except Exception as e: log.error("stars invoice: %s", type(e).__name__); await m.reply_text("Не удалось создать счёт. Звёзды не списаны, попробуйте позже.")
async def pre_checkout(u, c):
    q = u.pre_checkout_query; o = db.order(q.invoice_payload); err = pay.stars_bad(o, q.from_user.id, q.currency, q.total_amount)
    if not err and o["status"] in ("paid", "refunded"): err = "Этот счёт уже оплачен. Создайте новый в боте."
    await q.answer(ok=not err, error_message=err or None)
async def stars_paid(u, c):
    """Звёзды списаны: сначала начисляем, потом отвечаем. Чужой или неизвестный платёж возвращаем."""
    p, uid = u.effective_message.successful_payment, u.effective_user.id; o = db.order(p.invoice_payload)
    if pay.stars_bad(o, uid, p.currency, p.total_amount) or not db.paid(o["id"], pay.ITEMS):
        if o and o["ext_id"] == p.telegram_payment_charge_id: return                     # повтор того же сообщения
        log.error("stars mismatch"); await c.bot.refund_star_payment(uid, p.telegram_payment_charge_id); await u.effective_message.reply_text("Этот платёж не подошёл к счёту. Звёзды вернул."); return
    db.charge(o["id"], p.telegram_payment_charge_id); await paid_note(c.bot, o)
async def refund(u, c):
    """Владелец: /refund номер_счёта. Telegram возвращает только всю сумму."""
    if not OWNER or u.effective_user.id != OWNER: return
    m = u.effective_message; o = db.order(c.args[0]) if c.args else None
    if not o or o["provider"] != "stars" or o["status"] != "paid": await m.reply_text("Формат: /refund номер_счёта. Счёт должен быть оплачен звёздами."); return
    try: await c.bot.refund_star_payment(o["uid"], o["ext_id"])
    except Exception as e: log.error("refund: %s", type(e).__name__); await m.reply_text("Telegram не принял возврат. Ничего не изменилось."); return
    db.refunded(o["id"], pay.ITEMS); await m.reply_text(f"Вернул {o['stars']} ⭐. Остаток кредитов по этому счёту снят.")
    try: await c.bot.send_message(o["uid"], f"↩️ Возврат по счёту {o['id']}: {o['stars']} ⭐ вернулись на ваш баланс Telegram.")
    except Exception as e: log.warning("refund note: %s", type(e).__name__)
async def cmd_terms(u, c): await u.effective_message.reply_text(TERMS, reply_markup=terms_kb(sess(u.effective_user.id)))

async def pay_button(u, c, d):
    m, uid = u.effective_message, u.effective_user.id; key, _, arg = d.partition(":")
    if key == "bal": await shop(u)
    elif key in ("buy", "pay") and isinstance(m, web.Msg): await shop(u)
    elif key == "buy" and arg in pay.ITEMS and not pay.TG_ALL: await stars_invoice(m, uid, arg, c.bot)
    elif key == "pay" and arg.startswith("stars:") and arg[6:] in pay.ITEMS: await stars_invoice(m, uid, arg[6:], c.bot)
    elif key == "pay" and not pay.TG_ALL: await shop(u, "Теперь здесь оплата звёздами Telegram.")
    elif key == "buy" and arg in pay.ITEMS:
        rows = [[(f"⭐ Звёзды Telegram · {pay.ITEMS[arg]['stars']}", f"pay:stars:{arg}")]] + ([[("💳 Карта или СБП (ЮKassa)", f"pay:yoo:{arg}")]] if pay.yoo_on() else []) + ([[("₿ Криптовалюта (CryptoBot)", f"pay:crypto:{arg}")]] if pay.crypto_on() else [])
        await m.reply_text(f"{pay.ITEMS[arg]['title']}: {pay.ITEMS[arg]['rub']} ₽ или {pay.ITEMS[arg]['stars']} ⭐\nКак оплатить?", reply_markup=kb(*rows, [("⬅️ Назад", "bal")]))
    elif key == "pay":
        prov, _, item = arg.partition(":")
        if item not in pay.ITEMS or not {"yoo": pay.yoo_on, "crypto": pay.crypto_on}.get(prov, lambda: False)(): return
        try: oid, url = await pay.create(db, uid, item, prov, getattr(c, "back", None) or f"https://t.me/{c.bot.username}")
        except Exception as e: log.error("pay create %s: %s", prov, type(e).__name__); await m.reply_text("Не удалось создать счёт. Деньги не списаны, попробуйте позже."); return
        await m.reply_text(f"Счёт: {pay.ITEMS[item]['title']}, {pay.ITEMS[item]['rub']} ₽\nНомер: {oid}\n\nНачислю сам в течение минуты после оплаты.",
                           reply_markup=KB([[B("Оплатить", url=url)], [B("🔄 Проверить оплату", callback_data=f"chk:{oid}")]]))
    elif key == "chk":
        o = db.order(arg)
        if not o or o["uid"] != uid: return
        try: r = await pay.check(db, arg)
        except Exception as e: log.error("pay check: %s", type(e).__name__); r = "pending"
        if r == "paid_now": await paid_note(c.bot, o)
        else: await m.reply_text({"paid": "✅ Уже начислено.", "canceled": "Счёт отменён или истёк. Создайте новый."}.get(r, "Оплата пока не пришла. Проверю сам, платить второй раз не нужно."))

async def paid_note(bot, o):
    it = pay.ITEMS[o["item"]]
    await bot.send_message(o["uid"], f"✅ Оплата прошла: {it['title']}.\nНачислено {it['credits']} кредитов, баланс: {db.user(o['uid'])['credits']}." + ("\n📁 Медкарта доступна." if it.get("plan") else "") + f"\nНомер счёта: {o['id']}")
    if it.get("plan") and db.f: await resume_card(bot, o["uid"])

async def resume_card(bot, uid):
    """Оплатили подписку: достаём отложенный разбор. При сбое черновик возвращается."""
    d = await asyncio.to_thread(db.take_draft, uid)
    if not d: return
    try: await finish_card(lambda t, **k: bot.send_message(uid, t, **k), uid, d)
    except Exception as e: log.error("resume card: %s", type(e).__name__); await asyncio.to_thread(db.put_draft, uid, d); await bot.send_message(uid, "Оплата на месте, но сохранить разбор в медкарту не получилось. Он у меня, нажмите ещё раз.", reply_markup=kb([("🔄 Сохранить", "mk:retry")]))

async def pay_loop(bot):
    while True:
        await asyncio.sleep(25)
        try: rows = db.pending()
        except Exception as e: log.error("pay loop: %s", type(e).__name__); continue
        for o in rows:
            try:
                if await pay.check(db, o["id"]) == "paid_now": await paid_note(bot, o)
            except Exception as e: log.error("pay loop: %s", type(e).__name__)

async def remind_loop(bot):
    while True:
        await asyncio.sleep(60)
        try: rows = db.due()
        except Exception as e: log.error("remind loop: %s", type(e).__name__); continue
        for r in rows:
            v = db.dec(r["body"]) if r["body"] else None
            try:
                if v: await bot.send_message(r["uid"], f"📅 Напоминаю о визите\n{v['t']}\n\nВозьмите документы, прошлые анализы и список лекарств.", reply_markup=kb([("📝 Подготовить вопросы врачу", "goprep")]))
                else: await bot.send_message(r["uid"], "⏰ Вы просили напомнить. Как самочувствие? Если есть новые анализы, пришлите их, и я сравню.", reply_markup=kb([("🩺 Начать приём", "new")]))
            except Exception as e: log.error("remind: %s", type(e).__name__)

async def owner(u, c):
    if not OWNER or u.effective_user.id != OWNER: return
    m = u.effective_message
    if m.text.startswith("/stats"):
        x = db.stats(); await m.reply_text(f"👥 Пользователей: {x['users']}\n📋 Платных разборов: {x['reports']}\n💳 Оплат: {x['paid']} на {x['rub']} ₽\n🤖 Запросов сегодня: {used['all']} из {TOTAL_LIMIT}")
    else:
        try: uid, n = int(c.args[0]), int(c.args[1]); assert 0 < n <= 100000
        except (IndexError, ValueError, AssertionError): await m.reply_text("Формат: /give ID кредиты"); return
        db.give(uid, n); await m.reply_text(f"Начислено {n} кредитов пользователю {uid}.")

async def support(u, c): await u.effective_message.reply_text("Вопрос по оплате: пришлите номер счёта" + (f" в @{SUPPORT}." if SUPPORT else " владельцу бота."))

async def not_ready(m, t):
    if core.is_crisis(t): await m.reply_text(core.CRISIS)
    elif core.is_danger(t): await m.reply_text(core.URGENT)

async def drug_fresh(d, c):
    k = hashlib.sha256((thai.comp_text(d) + "|" + d["form"] + "|" + c + ("|en" if i18n.en() else "")).lower().encode()).hexdigest(); r = db.drug_web(k)
    if r: return r
    x = await asyncio.wait_for(ai.responses.create(**thai.request(d, MODEL_CHAT, c)), 150); us = getattr(x, "usage", None)
    if us: log.info("tokens model=%s web in=%s out=%s calls=%s", MODEL_CHAT, us.input_tokens, us.output_tokens, sum(getattr(o, "type", "") == "web_search_call" for o in x.output))
    return db.drug_web(k, thai.fresh(d, x))

async def drug(u, s, text=""):
    """ИИ читает упаковку, аналоги подбирает thai.py по списку. Списание только за найденное."""
    m, uid = u.effective_message, u.effective_user.id
    if s.busy: await m.reply_text("Ещё думаю над прошлым сообщением. Подождите немного."); return
    c = country(uid)
    if not c or (not s.drug and not text): await ask_for(u, s, "drug"); return
    price, hid, ok = drug_price(uid)[0], None, False
    if price:
        try: hid = db.hold(uid, price)
        except NoCredits: await shop(u, f"Не хватает кредитов: нужно {price}."); return
    if not take_limit(uid):
        if hid: db.settle(hid, False)
        await m.reply_text("На сегодня лимит исчерпан. Попробуйте завтра."); return
    s.busy = True; data, s.drug = s.drug + ([{"type": "text", "text": text[:500]}] if text else []), []
    try:
        await m.reply_text("🔎 Читаю состав, обычно до минуты.")
        d = thai.read(await ask_ai(MODEL_CHAT, [{"role": "system", "content": thai.ASK + i18n.ai_json()}, {"role": "user", "content": data}], 5000, response_format={"type": "json_object"}))
        if S.get(uid) is not s or not s.consent: return     # данные удалили, пока шёл ответ
        if not d: s.wait = "drug"; await m.reply_text("Не смог определить состав. Напишите название латиницей и дозу или пришлите чёткое фото стороны, где указан состав. Поиск не списан."); return
        where, L = geo.name(c), i18n.en(); more = kb([("🔎 Искать ещё", "th:drug"), ("❓ Задать вопрос", "q")])
        body, card, found = await asyncio.to_thread(thai.answer, d) if c == "th" else (thai.plain(d), "", False)
        await m.reply_text(core.to_html(body), parse_mode="HTML")
        if card: await m.reply_text(core.to_html(card), parse_mode="HTML"); ok = found
        await m.reply_text("🌐 Список 2020 года, поэтому проверяю свежие варианты в интернете. Обычно 1-2 минуты." if c == "th" else "🌐 Ищу, что продаётся в этой стране. Обычно 1-2 минуты.")
        try: r = await drug_fresh(d, c)
        except Exception as e: log.error("drug web: %s", type(e).__name__); r = None
        if S.get(uid) is not s or not s.consent: return
        note = ""
        if r:
            card = "" if card or (c in ("ru", "by") and not L) else thai.card(d, r.get("card") or "")
            await m.reply_text(thai.fresh_html(r, geo.name(c, L)), parse_mode="HTML", reply_markup=None if card else more, disable_web_page_preview=True); ok = bool(found or r["exact"] or r["near"])
            if card: await m.reply_text(core.to_html(card), parse_mode="HTML", reply_markup=more)
            note = "\n\nНайдено в интернете: " + ("; ".join(p["name"] + " (" + p["comp"] + ")" for p in r["exact"] + r["near"]) or "ничего")
        elif c == "th": await m.reply_text("🌐 Проверить в интернете не получилось. Ответ выше составлен только по списку 2020 года.", reply_markup=more)
        else: s.wait = "drug"; await m.reply_text("Не получилось найти: сервис не ответил. Поиск не списан. Пришлите название или фото ещё раз через минуту."); return
        s.wait = ""; s.history += [{"role": "user", "content": [{"type": "text", "text": f"Аналог лекарства, страна {where}: " + d["name"]}]}, {"role": "assistant", "content": body + note}]
        if ok and not price and uid != OWNER: db.set(uid, "drugs", db.user(uid)["drugs"] + 1)
    except Exception as e:
        log.error("drug: %s", type(e).__name__); s.wait = "drug"
        await m.reply_text("Не получилось найти: сервис не ответил." + ("" if ok else " Поиск не списан.") + " Пришлите название или фото ещё раз через минуту.")
    finally:
        s.busy = False
        if hid: db.settle(hid, ok)

async def on_text(u, c):
    s = await ready(u); t = u.effective_message.text
    if s: await handle(u, c, s, t)
    else: await not_ready(u.effective_message, t)

async def on_voice(u, c):
    s = await ready(u); m = u.effective_message
    if not s: return
    v = m.voice or m.audio
    if (v.duration or 0) > 300 or (v.file_size or 0) > 19_000_000: await m.reply_text("Слишком длинная запись. Пришлите до 5 минут."); return
    ext = "ogg" if m.voice else (getattr(v, "file_name", None) or "").rsplit(".", 1)[-1].lower()
    if ext not in ("ogg", "mp3", "m4a", "wav", "webm", "flac", "mp4"): await m.reply_text("Этот формат не понимаю. Запишите голосовое в Telegram."); return
    await hear(u, c, s, lambda: v.get_file(), ext)

async def hear(u, c, s, fetch, ext):
    """Голос из Telegram или с сайта: распознаём, показываем текст и отвечаем."""
    m = u.effective_message
    if not take_limit(u.effective_user.id): await m.reply_text("На сегодня лимит исчерпан. Если состояние ухудшается, обратитесь к врачу или звоните 103."); return
    try:
        x = await fetch(); f = io.BytesIO(x if isinstance(x, bytes) else bytes(await x.download_as_bytearray())); f.name = "voice." + ext
        L = i18n.LANG.get(); hint = {"extra_body": {"languages": [L]}} if MODEL_STT == "gpt-transcribe" else {"language": L}
        t = ((await ai.audio.transcriptions.create(model=MODEL_STT, file=f, **hint)).text or "").strip()
    except Exception as e:
        log.error("voice: %s", type(e).__name__); await m.reply_text("Не смог распознать голосовое. Напишите текстом. Если вам плохо, звоните 103 или 112."); return
    if not t: await m.reply_text("Не расслышал. Запишите ещё раз или напишите текстом."); return
    await m.reply_text("🎙 " + t[:3500])
    await handle(u, c, s, t)

async def handle(u, c, s, t):
    t = i18n.back(t)
    m, uid = u.effective_message, u.effective_user.id
    if t in (START, UPLOAD, CARD, BAL, PDF, ABOUT, PREP, RX, DIARY, REM, SITE, ANALOG): s.wait = ""
    if t == START: await new_visit(u, s)
    elif t == UPLOAD: await m.reply_text("Пришлите фото или PDF, можно несколько. Подойдут анализы, УЗИ, МРТ, КТ, ЭКГ, выписки и заключения врачей. Рентген и другие снимки я тоже смотрю: лучше отправить их файлом, без сжатия, и без бликов. Документ на другом языке переведу. Номер полиса и адрес закройте.")
    elif t == PDF: await send_pdf(u, s)
    elif t == CARD: await show_card(u)
    elif t == BAL: await shop(u)
    elif t == ABOUT: await m.reply_text(ABOUT_T, reply_markup=kb([("📄 Условия и данные", "terms")], [("🌐 Язык / Language", "lang"), ("🌍 Страна", "geo")]))
    elif t == PREP: await ask_for(u, s, "prep")
    elif t == RX: await ask_for(u, s, "rx")
    elif t == DIARY: await diary_button(u, s, "d:menu")
    elif t == REM: await remind_button(u, s, "rem")
    elif t == SITE and web.URL: await site(u)
    elif t == ANALOG: await ask_for(u, s, "drug")
    elif s.wait and not (core.is_danger(t) or core.is_crisis(t)):
        w = s.wait
        if w.startswith("geo:"): await geo_set(u, s, geo.find(t)); return
        if w in ("prep", "rx"):
            if len(s.pending) >= 15: await m.reply_text("Данных уже достаточно.", reply_markup=go(w)); return
            s.pending.append({"type": "text", "text": t[:3000]}); await m.reply_text("Записал. Можно добавить ещё или прислать документы.", reply_markup=go(w)); return
        if w == "about":
            s.wait = ""; s.pending.append({"type": "text", "text": "О себе: " + t[:3000]}); await m.reply_text("Спасибо, учту.", reply_markup=choose()); return
        if w == "drug": await drug(u, s, t); return
        if w == "visit": await visit_write(u, s, t); return
        if w.startswith("d:"): await diary_write(u, s, w[2:], t); return
        s.wait = ""
        if not db.f or not db.user(uid)["card_consent"]: return
        if w == "profile" and plan(uid) == "pro": db.add_profile(uid, t); s.clear(); await show_card(u)
        elif w == "find": q = t.lower()[:60]; await show_docs(u, [d for d in db.docs(uid) if q in (json.dumps(d["meta"], ensure_ascii=False) + d["report"]).lower()], f"🔎 {t[:60]}")
    else: await think(u, c, s, t[:6000])

async def wipe(u, c):
    if not await allowed(u): return
    uid = u.effective_user.id; web.W.pop(uid, None); S.pop(uid, None); a = db.user(uid); db.set(uid, "terms", 0); db.take_draft(uid) if db.f else None; has = " Медкарта осталась." * bool(a["card_consent"]) + " Дневник остался." * bool(a["diary_consent"]) + " Напоминания остались." * bool(db.f and db.reminders(uid))
    await u.effective_message.reply_text("Переписка удалена из памяти бота. Сообщения в этом чате удалите сами." + has + " Чтобы начать заново, нажмите /start.")

async def on_file(u, c):
    s = await ready(u)
    if not s: return
    m = u.effective_message
    if len(s.pending) >= 15: await m.reply_text("Файлов уже много. Получите заключение, потом пришлите остальные."); return
    try:
        if m.photo: f, mime, name = m.photo[-1], "image/jpeg", "photo.jpg"
        else: f, mime, name = m.document, m.document.mime_type or "", (m.document.file_name or "file")[-60:]
        if (f.file_size or 0) > 15_000_000: await m.reply_text("Файл больше 15 МБ. Пришлите поменьше."); return
        if mime not in ("application/pdf", "image/jpeg", "image/png", "image/webp"): await m.reply_text("Принимаю фото (JPG, PNG) и PDF."); return
        data = bytes(await (await f.get_file()).download_as_bytearray())
    except Exception as e:
        log.error("file error: %s", type(e).__name__)
        await m.reply_text("Не смог открыть файл. Попробуйте прислать фото."); return
    await take_file(u, s, data, mime, name, m.caption)

async def take_file(u, s, data, mime, name, caption=None):
    """Общий приём файла: из Telegram и с сайта."""
    m = u.effective_message
    if len(s.pending) >= 15: await m.reply_text("Файлов уже много. Получите заключение, потом пришлите остальные."); return
    if s.wait == "drug":                      # фото упаковки не смешиваем с анализами
        try: s.drug = (s.drug + (await asyncio.to_thread(core.pdf_parts, data, 3) if mime == "application/pdf" else [core.image_part(await asyncio.to_thread(lambda: core.jpeg(core.open_image(data))))]))[-4:]
        except Exception as e: log.error("file error: %s", type(e).__name__); await m.reply_text("Не смог открыть файл. Попробуйте прислать фото."); return
        if caption: s.drug.append({"type": "text", "text": caption[:500]})
        await m.reply_text("Фото принято. Можно добавить другую сторону этой же упаковки.", reply_markup=kb([("🔎 Найти аналог · " + ("бесплатно" if not drug_price(u.effective_user.id)[0] else f"{DRUG} кр."), "th:find")])); return
    try:
        s.pending += await asyncio.to_thread(core.pdf_parts, data) if mime == "application/pdf" else [core.image_part(await asyncio.to_thread(lambda: core.jpeg(core.open_image(data))))]
        if sum(len(x["data"]) for x in s.files) + len(data) < 25_000_000: s.files.append({"name": name, "mime": mime, "data": base64.b64encode(data).decode()})
    except Exception as e:
        log.error("file error: %s", type(e).__name__)
        await m.reply_text("Не смог открыть файл. Попробуйте прислать фото."); return
    if caption: s.pending.append({"type": "text", "text": caption[:2000]})
    if core.is_crisis(caption): await m.reply_text(core.CRISIS)
    elif core.is_danger(caption): await m.reply_text(core.URGENT)
    if s.wait in ("prep", "rx"): await m.reply_text("Файл принят. Можно добавить ещё.", reply_markup=go(s.wait)); return
    if s.wait.startswith("d:"): s.wait = ""
    await m.reply_text("Файл принят. Добавьте ещё, опишите жалобы или выберите разбор.\n\n⚡ Быстрая: показатели простыми словами, документ на другом языке переведу.\n🔬 Глубокая: причины, что делать, увеличение снимков и вторая проверка.", reply_markup=choose())

async def on_button(u, c):
    q = u.callback_query; await q.answer()
    if not await allowed(u): return
    uid = u.effective_user.id; s = sess(uid); d = q.data
    agreed(uid, s)
    if d == "lang": await lang_menu(q.message); return
    if d[:5] == "lang:" and d[5:] in i18n.LANGS: await set_lang(u, d[5:]); return
    if d == "terms": await q.message.reply_text(TERMS, reply_markup=terms_kb(s)); return
    if d.startswith("l:"): await legal_button(u, s, d[2:]); return
    if d == "ok":                            # соглашение и согласие на данные принимаются отдельно (ч. 1 ст. 9 152-ФЗ)
        if s.consent: await new_visit(u, s); return
        db.user(uid, BONUS); db.accept(uid, "offer", legal.VER, legal.sha("offer"))
        await q.message.reply_text(legal.ask(), reply_markup=kb([("✅ Согласен, начать", "okd")], [("✍️ Полный текст", "l:cons"), ("🔒 Политика", "l:priv")])); return
    if d == "okd":
        if not s.consent: db.user(uid, BONUS); db.accept(uid, "cons", legal.VER, legal.sha("cons")); db.set(uid, "terms", legal.VER); s.consent = True
        await new_visit(u, s); return
    if d == "w:out": db.web_out(uid); await q.message.reply_text("Готово: на сайте вышли со всех устройств."); return
    if d.split(":")[0] in ("bal", "buy", "pay", "chk"): await pay_button(u, c, d); return
    if not s.consent: await ask_consent(u); return
    if d == "new": await new_visit(u, s)
    elif d == "z:menu": await tz_menu(q.message)
    elif d.startswith("z:"):
        z = int(d[2:]) if d[2:].lstrip("-").isdigit() else 180
        if abs(z) <= 840: db.set(uid, "tz", z); i18n.enter(db.prefs(uid)); await remind_button(u, s, "r:visit")
    elif d == "pdf": await send_pdf(u, s)
    elif d == "q": await q.message.reply_text("Спрашивайте, что осталось непонятным. Это бесплатно.")
    elif d == "now": await report(u, c, s, "deep")
    elif d == "sure": await report(u, c, s, "deep", True)
    elif d in ("quick", "prep", "rx", "thai"): await report(u, c, s, "quick" if d == "thai" else d)
    elif d == "geo" or d.startswith("geo:"): await geo_button(u, s, d)
    elif d.startswith("th:"): await thai_button(u, s, d)
    elif d == "goprep": await ask_for(u, s, "prep")
    elif d.startswith("d:"): await diary_button(u, s, d)
    elif d == "save": await save(u, s)
    elif d.startswith("mk:"): await make_card(u, s, d[3:])
    elif d == "rem" or d.startswith("r:"): await remind_button(u, s, d)
    elif d in ("rd:7", "rd:30", "rd:90"): db.remind(uid, int(d[3:])); await q.message.reply_text("⏰ Хорошо, напомню.", reply_markup=kb([("⏰ Все напоминания", "rem")]))
    elif d.startswith("c"): await card_button(u, c, s, d)

async def legal_button(u, s, k):
    m, uid = u.effective_message, u.effective_user.id
    if k in legal.DOCS:
        ps = legal.pages(k); last = None if s.consent else kb([("✅ Согласен, начать", "okd")] if k == "cons" and db.accepted(uid, "offer", legal.VER) else [("🩺 Начать", "ok")])
        for i, p in enumerate(ps): await m.reply_text(p, parse_mode="HTML", disable_web_page_preview=True, reply_markup=last if i == len(ps) - 1 else None)
    elif k == "del": await m.reply_text("Отозвать согласие и удалить всё: медкарту, все профили, дневник, напоминания и переписку?\n\nВосстановить их будет нельзя. Кредиты, подписка и сведения об оплате останутся.", reply_markup=kb([("🗑 Да, удалить всё", "l:dely")], [("Оставить", "terms")]))
    elif k == "dely":
        db.del_card(uid); db.set(uid, "terms", 0); db.accept(uid, "revoked", legal.VER); S.pop(uid, None); web.W.pop(uid, None)
        await m.reply_text("Согласие отозвано, данные удалены из базы бота. Сообщения в этом чате удалите сами. Чтобы вернуться, нажмите /start.")

async def site(u):
    """Одноразовый вход на сайт: ссылка для телефона и код для компьютера."""
    if isinstance(u.effective_message, web.Msg): return
    c = web.new_code(u.effective_user.id, getattr(u.effective_user, "first_name", ""))
    await u.effective_message.reply_text("🌐 Кабинет\n\nТе же медкарта, дневник и кредиты, что и здесь. Код вводить не нужно, просто нажмите кнопку.\n\n"
        f"💻 Для другого устройства: откройте {web.URL}/app и введите код <code>{c[:4]}-{c[4:]}</code>\n\nКод и кнопка «В браузере» действуют 10 минут и один раз. Не пересылайте это сообщение: по нему открывается ваша медкарта.", parse_mode="HTML", disable_web_page_preview=True,
        reply_markup=KB([[B("🩺 Открыть кабинет", web_app=WebAppInfo(web.URL + "/app"))], [B("🌐 В браузере", url=f"{web.URL}/app#{c}"), B("📋 Копировать код", copy_text=CopyTextButton(f"{c[:4]}-{c[4:]}"))]]))
async def cmd_site(u, c):
    if await ready(u): await (site(u) if web.URL else u.effective_message.reply_text("Сайт пока не подключён."))

async def other(u, c):
    if await ready(u): await u.effective_message.reply_text("Понимаю текст, голосовые, фото и PDF.")

async def on_error(u, c):
    log.error("handler error: %s", type(c.error).__name__)
    if isinstance(c.error, StoreDown) and getattr(u, "effective_message", None):          # база не ответила: ничего не списано
        try: await u.effective_message.reply_text("Хранилище не отвечает. Попробуйте через минуту. Если вам плохо, не ждите меня и звоните 103 или 112.")
        except Exception as e: log.error("down note: %s", type(e).__name__)

async def cleaner():
    while True:
        await asyncio.sleep(300)
        for uid in [k for k, s in S.items() if not s.busy and time.time() - s.seen > TTL]: S.pop(uid, None)
        if web.B: web.clean()

async def setup(app):
    db.release_all()
    app.bot_data["tasks"] = [asyncio.create_task(x) for x in (cleaner(), pay_loop(app.bot), remind_loop(app.bot))]
    if env("WEB_PORT") and web.URL:          # сбой сайта не должен останавливать бота
        try: app.bot_data["web"] = await web.start(sys.modules[__name__], app.bot, int(env("WEB_PORT")))
        except Exception as e: log.error("web start: %s", type(e).__name__)
    cmds = [("start", "Начать"), ("balance", "Баланс и подписка"), ("card", "Медкарта"), ("diary", "Дневник"), ("remind", "Напоминания"), ("analog", "Аналог лекарства"), ("country", "Моя страна"), *([("site", "Кабинет на сайте")] if web.URL else []), ("language", "Язык / Language"), ("delete", "Удалить переписку"), ("paysupport", "Вопрос по оплате")]
    await app.bot.set_my_commands([BotCommand(*x) for x in cmds])
    await app.bot.set_my_commands([BotCommand(x, i18n.tr(y, "en").replace("Язык / ", "")) for x, y in cmds], language_code="en")
    if web.URL:
        try: await app.bot.set_chat_menu_button(menu_button=MenuButtonWebApp("Кабинет", WebAppInfo(web.URL + "/app")))
        except Exception as e: log.warning("menu button: %s", type(e).__name__)
    await profile(app.bot)

ABOUT_SHORT = "🩺 ИИ-доктор 24/7: объяснит анализы и снимки, разберёт симптомы, ведёт медкарту семьи и напомнит о приёме"
ABOUT_LONG = """👋🤖 Привет! Я ИИ-доктор Пульс 💙

✨ Чем помогу:

🩺 Расспрошу о симптомах и назову возможные причины 🔍
⏱ Оценю срочность и подскажу, к какому врачу идти 🧭
🧪 Объясню анализы и выписки, даже на чужом языке 📋
🩻 Рассмотрю снимки, УЗИ, КТ и МРТ с увеличением 🔎
💊 Расскажу о назначенных лекарствах и их сочетаниях
📝 Составлю вопросы к приёму ✅

📸 Просто пришлите фото или PDF

🚀 Жмите «Старт», и начнём 👇"""

SHORT_EN = "🩺 AI doctor 24/7: explains tests and scans, goes through symptoms, keeps family health records and reminds you of visits"
LONG_EN = """👋🤖 Hi! I am AI doctor Pulse 💙

✨ How I can help:

🩺 Ask about your symptoms and name possible causes 🔍
⏱ Tell how urgent it is and which doctor to see 🧭
🧪 Explain tests and discharge summaries in plain words 📋
🩻 Look at X-rays, ultrasound, CT and MRI up close 🔎
💊 Explain your medicines and how they combine
🌍 Read documents in any language, find medicine equivalents

📸 Just send a photo or PDF

🚀 Tap “Start” and let's begin 👇"""

async def profile(bot):
    """Имя, описание и аватар ставятся сами. Сбой здесь не мешает работе бота."""
    async def step(f):
        try: await f()
        except Exception as e: log.warning("profile: %s", type(e).__name__)
    async def name():
        if (await bot.get_my_name()).name != NAME: await bot.set_my_name(NAME)
    async def short():
        if (await bot.get_my_short_description()).short_description != ABOUT_SHORT: await bot.set_my_short_description(ABOUT_SHORT)
    async def long():
        if (await bot.get_my_description()).description != ABOUT_LONG: await bot.set_my_description(ABOUT_LONG)
    async def photo():
        # меняем один раз на каждую новую картинку: поставленный вручную аватар при перезапуске не трогаем
        pic = (HERE / "assets/avatar.jpg").read_bytes(); mark = Path(db.path).parent / ".avatar"; h = hashlib.sha256(pic).hexdigest()
        if mark.exists() and mark.read_text() == h: return
        await bot.set_my_profile_photo(InputProfilePhotoStatic(pic)); mark.write_text(h)
    async def name_en():
        if (await bot.get_my_name(language_code="en")).name != "Doctor Pulse": await bot.set_my_name("Doctor Pulse", language_code="en")
    async def short_en():
        if (await bot.get_my_short_description(language_code="en")).short_description != SHORT_EN: await bot.set_my_short_description(SHORT_EN, language_code="en")
    async def long_en():
        if (await bot.get_my_description(language_code="en")).description != LONG_EN: await bot.set_my_description(LONG_EN, language_code="en")
    for f in (name, short, long, name_en, short_en, long_en, photo): await step(f)

async def stop(app):
    for t in app.bot_data["tasks"]: t.cancel()
    if app.bot_data.get("web"): await app.bot_data["web"].cleanup()

async def cmd_balance(u, c):
    if await ready(u): await shop(u)
async def cmd_card(u, c):
    if await ready(u): await show_card(u)

async def cmd_diary(u, c):
    s = await ready(u)
    if s: await diary_button(u, s, "d:menu")

async def cmd_thai(u, c):
    s = await ready(u)
    if s: await ask_for(u, s, "drug")
async def cmd_country(u, c):
    s = await ready(u)
    if s: await geo_button(u, s, "geo")
async def cmd_remind(u, c):
    s = await ready(u)
    if s: await remind_button(u, s, "rem")

def trkb(m, L):
    """Подписи кнопок на языке человека, данные кнопок не меняются."""
    if L != "en" or m is None: return m
    if isinstance(m, KB):
        d = m.to_dict()
        for row in d["inline_keyboard"]:
            for b in row: b["text"] = i18n.tr(b["text"], L)
        return KB.de_json(d, None)
    if isinstance(m, ReplyKeyboardMarkup): return ReplyKeyboardMarkup([[KeyboardButton(i18n.tr(b.text, L)) for b in r] for r in m.keyboard], resize_keyboard=True)
    return m
class LocalBot(ExtBot):
    """Язык и номер скорой подстраиваются под человека в одном месте: логика отвечает по-русски."""
    def _fit(self, uid, text, k):
        try: p = db.prefs(uid) if isinstance(uid, int) else {}
        except Exception as e: log.error("prefs: %s", type(e).__name__); p = {}
        L, th = p.get("lang") or "ru", p.get("country") or ""
        if k.get("reply_markup") is not None: k["reply_markup"] = trkb(k["reply_markup"], L)
        return i18n.tr(text, L, th) if L == "en" else core.sos_fit(text, th)
    async def send_message(self, chat_id, text, *a, **k):
        if isinstance(chat_id, int) and chat_id >= Store.WEB: db.post(chat_id, {"text": self._fit(chat_id, text, {}), "html": k.get("parse_mode") == "HTML"}); return None      # человек без Telegram прочитает в кабинете
        text = self._fit(chat_id, text, k); return await super().send_message(chat_id, text, *a, **k)
    async def send_photo(self, chat_id, photo, *a, **k): k["caption"] = self._fit(chat_id, k.get("caption"), k); return await super().send_photo(chat_id, photo, *a, **k)
    async def send_document(self, chat_id, document, *a, **k): k["caption"] = self._fit(chat_id, k.get("caption"), k); return await super().send_document(chat_id, document, *a, **k)
    async def send_invoice(self, chat_id, *a, **k): self._goods(k, db.prefs(chat_id).get("lang")); return await super().send_invoice(chat_id, *a, **k)
    async def create_invoice_link(self, *a, **k): self._goods(k, i18n.LANG.get()); return await super().create_invoice_link(*a, **k)
    async def answer_pre_checkout_query(self, *a, **k): k["error_message"] = i18n.tr(k.get("error_message")); return await super().answer_pre_checkout_query(*a, **k)
    @staticmethod
    def _goods(k, L):
        from telegram import LabeledPrice
        k["title"], k["description"], k["prices"] = i18n.tr(k["title"], L), i18n.tr(k["description"], L), [LabeledPrice(i18n.tr(x.label, L), x.amount) for x in k["prices"]]
i18n.menu([START, UPLOAD, CARD, BAL, PDF, ABOUT, PREP, RX, DIARY, REM, SITE, ANALOG])

def build(token):
    req = HTTPXRequest(connection_pool_size=64, connect_timeout=15, read_timeout=40, write_timeout=40, media_write_timeout=90, pool_timeout=15)
    a = Application.builder().bot(LocalBot(token, request=req, get_updates_request=HTTPXRequest(connection_pool_size=1))).concurrent_updates(True).post_init(setup).post_stop(stop).build()
    for n, f in (("start", start), ("delete", wipe), ("balance", cmd_balance), ("card", cmd_card), ("diary", cmd_diary), ("remind", cmd_remind), ("site", cmd_site), ("analog", cmd_thai), ("thailand", cmd_thai), ("country", cmd_country), ("language", cmd_lang), ("paysupport", support), ("terms", cmd_terms), ("refund", refund), ("give", owner), ("stats", owner)): a.add_handler(CommandHandler(n, f))
    a.add_handler(CallbackQueryHandler(on_button)); a.add_handler(PreCheckoutQueryHandler(pre_checkout)); a.add_handler(MessageHandler(filters.SUCCESSFUL_PAYMENT, stars_paid))
    a.add_handler(MessageHandler(filters.PHOTO | filters.Document.ALL, on_file))
    a.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    a.add_handler(MessageHandler(filters.VOICE | filters.AUDIO, on_voice)); a.add_handler(MessageHandler(filters.VIDEO | filters.VIDEO_NOTE, other))
    a.add_error_handler(on_error)
    return a

if __name__ == "__main__":
    path, key = env("DB_PATH", "/data/doctor.db"), env("MEDCARD_KEY", ""); db = RemoteStore(env("DB_REMOTE"), key, path).open() if place.RU else Store(path, key)
    ai = AsyncOpenAI(api_key=os.environ["OPENAI_API_KEY"], base_url=BASE, timeout=240, max_retries=0)
    build(os.environ["TELEGRAM_BOT_TOKEN"]).run_polling(drop_pending_updates=False)
