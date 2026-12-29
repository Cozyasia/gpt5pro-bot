import asyncio, json, os, sys, io
import pytest
from types import SimpleNamespace as N
from unittest.mock import AsyncMock, MagicMock
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import core, bot, diary, pay
from store import Store, NoCredits

def test_danger():
    for t in ["Давит в груди 20 минут", "грудь сильно болит", "задыхаюсь", "онемела правая рука", "рвота с кровью"]: assert core.is_danger(t), t
    for t in ["болит колено", "нет боли в груди", "низкий ферритин"]: assert not core.is_danger(t), t
    assert core.is_crisis("я не хочу жить")

def test_notes_added_by_code():
    t, r = core.parse_answer("[[РАЗБОР]]\n**Главное** анемия\n[[РЕЦЕПТ]]")
    assert r and core.NOTE in t and core.RX_NOTE in t and "[[" not in t
    t, r = core.parse_answer("Сколько вам лет?"); assert not r and core.NOTE not in t

def test_chunks_html():
    x = "\n".join(["**А** <b> & строка"] * 600); p = core.chunks(x)
    assert all(len(i) <= 3500 for i in p) and "\n".join(p) == x
    assert core.to_html("**а** <1") == "<b>а</b> &lt;1"

def test_pdf_roundtrip_and_scan():
    d = core.report_pdf("**Главное**\nДефицит железа вероятен, ферритин ниже нормы у пациентки.\n\n" + core.RX_NOTE + "\n" + core.NOTE, "Доктор Пульс")
    p = core.pdf_parts(d); assert p[0]["type"] == "text" and "ферритин" in p[0]["text"]
    from PIL import Image
    b = io.BytesIO(); Image.new("RGB", (300, 400), "white").save(b, "PDF")
    assert core.pdf_parts(b.getvalue())[0]["type"] == "image_url"

def upd(uid=1, text=None):
    m = MagicMock(text=text, caption=None, chat_id=uid, photo=None)
    for k in ("reply_text", "reply_photo", "reply_document"): setattr(m, k, AsyncMock())
    return N(effective_user=N(id=uid), effective_chat=N(type="private"), effective_message=m, callback_query=N(data="", answer=AsyncMock(), message=m))
CTX = N(bot=N(send_chat_action=AsyncMock()))
def texts(u): return [c.args[0] for c in u.effective_message.reply_text.call_args_list]
def fake(ans):
    create = AsyncMock(side_effect=ans if isinstance(ans, Exception) else None, return_value=None if isinstance(ans, Exception) else N(choices=[N(message=N(content=ans))]))
    bot.ai = N(chat=N(completions=N(create=create))); return create

def press(d, uid=1):
    if d == "ok": raw("ok", uid); return raw("okd", uid)
    return raw(d, uid)
def raw(d, uid=1):
    u = upd(uid); u.callback_query.data = d; asyncio.run(bot.on_button(u, CTX)); return u
def say(t, uid=1):
    u = upd(uid, t); asyncio.run(bot.on_text(u, CTX)); return u
def all_text(u): return "\n".join(texts(u))
CTX.bot.username = "x_bot"; CTX.bot.send_message = AsyncMock()

@pytest.fixture(autouse=True)
def fresh(tmp_path):
    bot.ASK_LANG = False; bot.i18n.enter({}); bot.S.clear(); bot.used.clear(); bot.hello_id = ""; bot.OPEN, bot.ALLOWED, bot.OWNER = False, {1, 3}, 9
    bot.db = Store(tmp_path / "d.db", "key"); CTX.bot.send_message.reset_mock()

def test_closed_and_consent():
    assert "закрытый тест" in all_text(say("привет", 2))
    cr = fake("x"); u = say("болит"); assert u.effective_message.reply_photo.called and not cr.called

def test_language_from_site():
    def go(uid, *a):
        u = upd(uid); u.effective_message.reply_photo = AsyncMock(return_value=N(photo=[])); asyncio.run(bot.start(u, N(args=list(a), bot=CTX.bot))); return u
    bot.ASK_LANG = True; seen = []; real = bot.allowed
    async def spy(u, code=""): r = await real(u, code); seen.append(bot.i18n.LANG.get()); return r
    bot.allowed = spy
    try:
        go(2, "site_en"); assert seen == ["en"] and not bot.db.prefs(2)                     # закрытый тест: отвечаем по-английски, запись не создаём
        go(1, "site_en"); assert bot.lang(1) == "en" and bot.db.user(1)["credits"] == 50     # подарок на месте, язык не переспрашиваем
        bot.db.set(3, "lang", "ru") if bot.db.user(3, 50) else 0; go(3, "site_en"); assert bot.lang(3) == "ru"
        go(4, "site_xx"); assert seen[-1] == "ru"
    finally: bot.allowed = real

def test_paid_report():
    press("ok"); assert bot.db.user(1)["credits"] == 50
    cr = fake("Сколько лет? [[ГОТОВО]]"); u = say("давит в груди")
    assert texts(u)[0] == core.URGENT and "[[" not in all_text(u) and cr.call_args.kwargs["model"] == bot.MODEL_CHAT
    assert bot.db.user(1)["credits"] == 50
    cr = fake(RuntimeError("x")); u = press("now"); assert cr.await_count == 1 and "вернулись" in all_text(u) and bot.db.user(1)["credits"] == 50
    cr = fake("[[РАЗБОР]]\nСтенокардия.\n[[РЕЦЕПТ]]"); u = press("now")
    assert [k.kwargs["model"] for k in cr.call_args_list] == [bot.MODEL, bot.MODEL_CHECK] and "не выполнилась" in all_text(u) and "действующий рецепт" in all_text(u) and bot.db.user(1)["credits"] == 0
    cr = fake("x"); assert "уже готово" in all_text(press("now")) and not cr.called
    say("ещё болит"); cr = fake("x"); assert "Не хватает" in all_text(press("now")) and not cr.called
    assert say(bot.PDF).effective_message.reply_document.called

def test_holds_released_after_crash():
    bot.db.user(1, 50); bot.db.hold(1, 50); assert bot.db.user(1)["credits"] == 0
    bot.db.release_all(); bot.db.release_all(); assert bot.db.user(1)["credits"] == 50
    with pytest.raises(NoCredits): bot.db.hold(1, 51)

def card_user(uid=1, item="plus"):
    press("ok", uid); o = bot.db.new_order(uid, item, 390, "yoo"); bot.db.bind(o, f"e{uid}"); assert bot.db.paid(o, pay.ITEMS); press("copen", uid); return o

def test_card():
    assert "подписки" in all_text(press("ok") and press("card"))
    card_user(); s = bot.S[1]
    for date, v in (("01.02.2026", "6"), ("01.05.2026", "31")):
        s.report, s.saved, s.files = "Ферритин " + v, False, [{"name": "a.jpg", "mime": "image/jpeg", "data": "YWJj"}]
        fake(json.dumps({"title": "Кровь", "date": date, "category": "labs", "summary": "итог", "measurements": [{"name": "Ферритин", "value": v, "unit": "нг/мл", "ref": "15-150"}]})); press("save")
    assert "6 (01.02.26) → 31 (01.05.26)" in all_text(press("ctrend")) and "📈" in all_text(press("ctrend"))
    d = bot.db.docs(1)[0]["id"]; assert "Ферритин" in all_text(press(f"cd:{d}")) and press(f"co:{d}").effective_message.reply_document.called
    assert press("cexp").effective_message.reply_document.called
    press("cfind"); assert "🔎" in all_text(say("ферритин"))
    raw = b"".join(open(bot.db.path + x, "rb").read() for x in ("", "-wal") if os.path.exists(bot.db.path + x)); assert "Ферритин".encode() not in raw
    card_user(3); assert "не найдена" in all_text(press(f"cd:{d}", 3)) and not bot.db.docs(3)
    say("болит голова"); cr = fake("[[РАЗБОР]] ок"); press("now"); assert "31" in str(cr.call_args_list[0].kwargs["messages"][-1])
    assert "Про" in all_text(press("cpadd")); press("cdely"); assert not bot.db.docs(1) and bot.db.plan(1) == "plus"

class R:
    def __init__(s, d): s.d = d
    def json(s): return s.d
    def raise_for_status(s): pass

@pytest.mark.parametrize("prov", ["yoo", "crypto"])
def test_pay(prov, monkeypatch):
    for k in ("YOO_SHOP_ID", "YOO_SECRET_KEY", "CRYPTO_PAY_API_TOKEN"): monkeypatch.setenv(k, "x")
    st = {"paid": False, "sum": "99.00"}; ref = {}
    class H:
        def __init__(s, **k): pass
        async def __aenter__(s): return s
        async def __aexit__(s, *a): pass
        async def post(s, url, json=None, **k):
            ref["o"] = json["metadata"]["order"] if prov == "yoo" else json["payload"]
            return R({"id": "p1", "confirmation": {"confirmation_url": "https://p"}} if prov == "yoo" else {"ok": True, "result": {"invoice_id": 7, "bot_invoice_url": "https://p"}})
        async def get(s, url, **k):
            return R({"status": "succeeded" if st["paid"] else "pending", "amount": {"value": st["sum"], "currency": "RUB"}, "metadata": {"order": ref["o"]}} if prov == "yoo"
                     else {"result": {"items": [{"invoice_id": 7, "status": "paid" if st["paid"] else "active", "amount": st["sum"], "fiat": "RUB", "payload": ref["o"]}]}})
    monkeypatch.setattr(pay.httpx, "AsyncClient", H)
    press("ok"); press(f"pay:{prov}:c100"); o = ref["o"]
    assert "не пришла" in all_text(press("chk:" + o)); assert not texts(press("chk:" + o, 3))
    st.update(paid=True, sum="1.00"); press("chk:" + o); assert bot.db.user(1)["credits"] == 50
    st["sum"] = "99.00"; press("chk:" + o); press("chk:" + o)
    assert bot.db.user(1)["credits"] == 150 and CTX.bot.send_message.await_count == 1

def test_zoom_scan():
    from PIL import Image
    im = Image.new("RGB", (1000, 800), "gray"); im.paste("white", (500, 200, 900, 700)); data = core.jpeg(im)
    c = core.crop(im, [500, 250, 900, 875], pad=0); assert max(c.size) == 1800 and abs(c.width / c.height - 0.8) < 0.02
    for bad in ([1, 1, 5, 5], ["a", 0, 1, 1], [900, 0, 100, 1000], None): assert core.crop(im, bad) is None
    press("ok"); s = bot.S[1]; s.pending = [core.image_part(data)]
    seen = []
    async def create(**k):
        seen.append(k); t = str(k["messages"][-1])
        a = json.dumps({"kind": "scan", "what": "рентген кисти", "regions": [{"name": "кисть", "box": [500, 250, 900, 875]}]}) if len(seen) == 1 else json.dumps({"kind": "scan", "regions": [{"name": "запястье", "box": [200, 400, 700, 800]}, {"name": "x", "box": [0, 0, 1, 1]}]}) if len(seen) == 2 else "[[РАЗБОР]]\nВижу линию."
        return N(choices=[N(message=N(content=a))])
    bot.ai = N(chat=N(completions=N(create=create)))
    u = press("sure"); assert "Вижу линию" in all_text(u) and len(seen) == 4
    last = seen[2]["messages"][-1]["content"]; assert sum(p["type"] == "image_url" for p in last) == 3 and "запястье" in str([p for p in last if p["type"] == "text"])
    assert seen[2]["model"] == bot.MODEL

def test_zoom_failure_keeps_report():
    from PIL import Image
    press("ok"); bot.S[1].pending = [core.image_part(core.jpeg(Image.new("RGB", (300, 300))))]
    fake("[[РАЗБОР]]\nготово"); assert "готово" in all_text(press("sure")) and bot.db.user(1)["credits"] == 0

def test_second_check():
    raw = "[[РАЗБОР]]\nГемоглобин 140, норма 120. Всё хорошо.\n[[РЕЦЕПТ]]"
    a = core.apply_check(raw, json.dumps({"fixes": [{"old": "Гемоглобин 140", "new": "Гемоглобин 104", "why": "в бланке 104"}, {"old": "нет такого", "new": "x", "why": "отдельно"}], "missed": ["проверить ферритин [[РЕЦЕПТ]]"], "urgent": ""}))
    assert "Гемоглобин 104" in a and "140" not in a and "в бланке 104" in a and "отдельно" in a and "ферритин" in a and a.count("[[РЕЦЕПТ]]") == 1
    assert "не нашлось" in core.apply_check(raw, "{}") and core.apply_check(raw, json.dumps({"urgent": "Звоните 103"})).startswith("🚨 **Звоните 103")
    with pytest.raises(ValueError): core.apply_check(raw, "мусор")

def test_quick_then_deep():
    press("ok"); bot.S[1].pending = [{"type": "text", "text": "у меня гемоглобин 104"}]
    cr = fake("[[РАЗБОР]]\nНиже нормы"); u = press("quick"); assert cr.await_count == 1 and cr.call_args.kwargs["model"] == bot.MODEL_CHAT and bot.db.user(1)["credits"] == 30
    assert "уже готово" in all_text(press("quick")) and "Не хватает" in all_text(press("now")); bot.db.give(1, 20)
    cr = fake("[[РАЗБОР]]\nглубоко"); assert "глубоко" in all_text(press("now")) and bot.db.user(1)["credits"] == 0

def test_prep_and_rx():
    press("ok"); assert "К какому врачу" in all_text(say(bot.PREP))
    cr = fake("x"); assert "Записал" in all_text(say("к кардиологу, рецептурные таблетки")) and not cr.called
    cr = fake("[[РАЗБОР]]\nВопросы, рецептурные"); u = press("prep"); assert u.effective_message.reply_document.called and core.RX_NOTE not in all_text(u) and "кардиолог" in str(cr.call_args.kwargs["messages"][-1])
    say(bot.RX); cr = fake("x"); u = say("давит в груди"); assert core.URGENT in texts(u) and cr.called
    say("варфарин и ибупрофен"); cr = fake("[[РАЗБОР]]\nОпасное сочетание"); u = press("rx"); assert "Опасное" in all_text(u) and bot.S[1].wait == "" and bot.db.user(1)["credits"] == 10
    assert "Быстрая" in str(bot.choose().to_dict())

def test_diary():
    assert diary.parse("bp", "125 на 80, пульс 72 после сна") == ([125, 80, 72], "после сна") and diary.parse("bp", "80/125") is None and diary.parse("bp", "120") is None
    assert diary.parse("temp", "36,6")[0] == [36.6] and diary.parse("temp", "366") is None and diary.parse("sugar", "натощак 5.6") == ([5.6], "натощак")
    assert "103" in diary.alarm("bp", [190, 100]) and "сок" in diary.alarm("sugar", [3.1]) and not diary.alarm("bp", [120, 80])
    press("ok"); assert "Вести" in all_text(say(bot.DIARY)); press("d:open"); press("d:bp")
    assert "не записал" in all_text(say("не знаю")); assert "125/80" in all_text(say("125/80 72")); press("d:bp"); assert "🚨" in all_text(say("190/110"))
    assert press("d:chart").effective_message.reply_photo.called and press("d:pdf").effective_message.reply_document.called
    raw = open(bot.db.path, "rb").read(); assert b'"bp"' not in raw
    bot.S[1].pending = [{"type": "text", "text": "x"}]; cr = fake("[[РАЗБОР]]"  + "ok"); press("sure"); assert "190/110" in str(cr.call_args_list[0].kwargs["messages"][-1])
    assert not bot.db.diary(3); card_user(); assert len(bot.db.diary(1)) == 2
    press("d:pop"); assert len(bot.db.diary(1)) == 1; press("cdely"); assert not bot.db.diary(1) and not bot.db.user(1)["diary_consent"]

def test_old_database_upgrades(tmp_path):
    import sqlite3
    p = tmp_path / "old.db"; c = sqlite3.connect(p); c.execute("CREATE TABLE users(id INTEGER PRIMARY KEY, credits INTEGER NOT NULL DEFAULT 0 CHECK(credits>=0), plan TEXT DEFAULT '', until INTEGER DEFAULT 0, card_consent INTEGER DEFAULT 0, autosave INTEGER DEFAULT 0, profile INTEGER DEFAULT 0, created INTEGER)")
    c.execute("INSERT INTO users(id,credits) VALUES(5,70)"); c.commit(); c.close()
    for _ in range(2): u = Store(p, "k").user(5); assert u["credits"] == 70 and u["diary_consent"] == 0

def test_voice():
    press("ok"); fake("Сколько лет?"); tr = AsyncMock(return_value=N(text="болит колено")); bot.ai.audio = N(transcriptions=N(create=tr))
    u = upd(1); f = N(download_as_bytearray=AsyncMock(return_value=bytearray(b"x"))); u.effective_message.voice = N(duration=5, file_size=9, get_file=AsyncMock(return_value=f))
    asyncio.run(bot.on_voice(u, CTX)); assert texts(u) == ["🎙 болит колено", "Сколько лет?"] and tr.call_args.kwargs["extra_body"] == {"languages": ["ru"]}
    tr.side_effect = RuntimeError(); u.effective_message.reply_text.reset_mock(); asyncio.run(bot.on_voice(u, CTX)); assert "Не смог" in all_text(u)

def test_welcome_survives_timeout():
    u = upd(1); u.effective_message.reply_photo = AsyncMock(side_effect=RuntimeError()); asyncio.run(bot.start(u, CTX)); assert texts(u) == [bot.HELLO]
    u = upd(1); u.effective_message.reply_photo = AsyncMock(return_value=N(photo=[N(file_id="F1")])); asyncio.run(bot.start(u, CTX)); asyncio.run(bot.start(u, CTX))
    assert u.effective_message.reply_photo.call_args.args[0] == "F1" and not texts(u); bot.hello_id = ""

def test_asks_before_charging():
    press("ok"); bot.S[1].pending = [{"type": "text", "text": "Документ пациента:\nгемоглобин 104"}]
    cr = fake("[[РАЗБОР]]\nок"); u = press("now"); assert "не списаны" in all_text(u) and not cr.called and bot.db.user(1)["credits"] == 50
    assert "учту" in all_text(say("мне 32 года, усталость")) and not cr.called
    press("now"); assert "усталость" in str(cr.call_args_list[0].kwargs["messages"]) and bot.db.user(1)["credits"] == 0

def test_otc_has_no_prescription_note():
    assert core.RX_NOTE not in core.parse_answer("[[РАЗБОР]] Безрецептурные препараты по инструкции")[0] and core.RX_NOTE in core.parse_answer("[[РАЗБОР]] Рецептурные препараты")[0]

META = json.dumps({"title": "Рентген кисти", "category": "imaging", "summary": "итог"})
def analyse(name, uid=1):
    s = bot.S[uid]; s.clear(); s.pending = [{"type": "text", "text": "болит правая кисть"}]; s.files = [{"name": "a.jpg", "mime": "image/jpeg", "data": "YWJj"}]
    bot.db.give(uid, 50); fake("[[РАЗБОР]]\nсмотрю\n" + (f"[[ПАЦИЕНТ: {name}]]" if name else "")); u = press("now", uid); fake(META); return u
def buy(item, uid=1):
    o = bot.db.new_order(uid, item, 1, "yoo"); bot.db.bind(o, o); assert bot.db.paid(o, pay.ITEMS); asyncio.run(bot.paid_note(CTX.bot, bot.db.order(o)))
def names(uid=1): return [n for _, n in bot.db.profiles(uid)]

def test_card_from_name_through_payment():
    press("ok"); u = analyse("Иванов Д. С."); assert "медкарту на Иванов Д. С." in all_text(u) and "[[" not in all_text(u)
    u = press("mk:me"); assert "отложил" in all_text(u) and not bot.db.user(1)["card_consent"] and not bot.db.docs(1)
    bot.S.clear(); buy("c100"); assert not bot.db.docs(1)
    buy("plus"); assert names() == ["Иванов Д. С."] and bot.db.docs(1)[0]["meta"]["title"] == "Рентген кисти" and bot.db.doc(1, bot.db.docs(1)[0]["id"])["files"]
    buy("plus"); assert len(bot.db.docs(1)) == 1
    press("ok"); u = analyse("Иванов Дмитрий"); assert "Сохранить этот разбор" in all_text(u); press("mk:has"); press("mk:has"); assert len(bot.db.docs(1)) == 2
    analyse("Петрова А."); u = press("save"); assert "Петрова" in all_text(u); assert "подписку Про" in all_text(press("mk:kin")) and len(names()) == 1
    buy("pro"); assert names() == ["Иванов Д. С.", "Петрова А."] and len(bot.db.docs(1)) == 1

def test_card_keeps_diary_with_owner_and_refusal():
    press("ok"); press("d:open"); press("d:bp"); say("120/80"); analyse("Петрова А."); buy("plus"); assert "не сохраняю" in all_text(press("mk:no")) and not names()
    press("mk:kin"); assert names() == ["Я", "Петрова А."] and not bot.db.diary(1) and len(bot.db.docs(1)) == 1
    bot.db.choose(1, bot.db.profiles(1)[0][0]); assert len(bot.db.diary(1)) == 1

def test_no_offer_when_urgent_and_names():
    press("ok"); bot.S[1].pending = [{"type": "text", "text": "давит в груди"}]; fake("[[РАЗБОР]]\nПозвоните 103 или 112 прямо сейчас\n[[ПАЦИЕНТ: Иванов И.]]"); assert "медкарту" not in all_text(press("now"))
    assert core.same_person("Иванова А. П.", "иванова анна") and not core.same_person("Иванова А.", "Иванова М.") and not core.same_person("Я", "Иванов")
    assert core.patient("[[ПАЦИЕНТ: <b>x]]") == "" and core.patient("нет") == ""

def test_card_retry_after_failure(monkeypatch):
    press("ok"); analyse("Иванов И."); press("mk:me"); real = bot.file_doc
    monkeypatch.setattr(bot, "file_doc", AsyncMock(side_effect=RuntimeError())); buy("plus"); assert "нажмите ещё раз" in CTX.bot.send_message.call_args.args[1] and not bot.db.docs(1)
    monkeypatch.setattr(bot, "file_doc", real); u = upd(1); u.callback_query.data = "mk:retry"; u.get_bot = lambda: CTX.bot; asyncio.run(bot.on_button(u, CTX)); assert len(bot.db.docs(1)) == 1 and names() == ["Иванов И."]

def test_draft_deleted_on_wipe():
    press("ok"); analyse("Иванов И."); press("mk:me"); u = upd(1); asyncio.run(bot.wipe(u, CTX)); assert bot.db.take_draft(1) is None

def test_terms_open_before_consent():
    u = press("terms"); assert "за рубежом" in all_text(u) and "103" in all_text(u) and not bot.S[1].consent and "Условия" in bot.HELLO

def test_two_separate_consents_and_revoke():
    import legal
    u = raw("ok"); assert "зарубежном" in all_text(u) and "здоровье" in all_text(u) and not bot.S[1].consent and bot.db.accepted(1, "offer", legal.VER) and not bot.db.accepted(1, "cons", legal.VER)
    cr = fake("x"); say("болит"); assert not cr.called
    raw("okd"); assert bot.S[1].consent and bot.db.accepted(1, "cons", legal.VER)
    bot.db.visit_add(1, "ЛОР", [9e9]); press("l:del"); assert bot.db.reminders(1); press("l:dely"); assert not bot.db.reminders(1) and not bot.db.accepted(1, "offer", legal.VER)
    assert say("болит").effective_message.reply_photo.called and bot.db.user(1)["credits"] == 50
    bot.db.set(1, "terms", 1); bot.S.clear(); assert say("болит").effective_message.reply_photo.called      # старая редакция: спросить заново

def test_legal_pages():
    import legal
    from html.parser import HTMLParser
    for k in legal.DOCS:
        for p in legal.pages(k):
            st = []
            class P(HTMLParser):
                def handle_starttag(self, t, a): st.append(t)
                def handle_endtag(self, t): assert st.pop() == t
            P().feed(p); assert not st and "](" not in p and "**" not in p and len(p) < 6000
        u = press("l:" + k); assert "consultant.ru" in all_text(u)
    assert all(legal.WHO in d and legal.MAIL in d for d in legal.DOCS.values())
    assert "390" in legal.OFFER and "ст. 32" in legal.OFFER

def test_visit_dates():
    from datetime import datetime; import visit
    now = datetime(2026, 12, 28, 14, 0, tzinfo=diary.MSK); P = lambda x: visit.parse(x, now); D = lambda x: P(x)[0].strftime("%d.%m.%Y %H:%M")
    assert D("15 января в 10:30 кардиолог") == "15.01.2027 10:30" and P("15 января в 10:30 кардиолог")[2] == "кардиолог"
    assert D("завтра в 9 сдать кровь") == "29.12.2026 09:00" and P("завтра в 9 сдать кровь")[2] == "сдать кровь"
    assert D("30.12 18.45 ЛОР") == "30.12.2026 18:45" and D("в пятницу в 3 часа дня терапевт") == "01.01.2027 15:00" and D("к неврологу 5 мая") == "05.05.2027 09:00" and P("к неврологу 5 мая")[1:] == (False, "к неврологу")
    for bad in ("кардиолог", "сегодня в 10:00", "31.02 в 10:00", "01.01.2020 10:00", "завтра в 25:00"): assert P(bad) is None, bad
    assert [x.strftime("%d %H") for x in visit.when(P("30.12 18:45")[0], True, now)] == ["29 19", "30 16"]
    assert [x.strftime("%d %H:%M") for x in visit.when(P("сегодня в 15:00")[0], True, now)] == ["28 14:40"]

def test_visit_flow():
    press("ok"); assert "Пока нет" in all_text(say(bot.REM)); press("r:visit"); assert "Не понял" in all_text(say("кардиолог")); u = say("послезавтра в 10:30 кардиолог")
    assert "Записал" in all_text(u) and "кардиолог" in all_text(say(bot.REM)); rs = bot.db.reminders(1); assert len(rs) == 1 and len(rs[0]["ids"]) == 2
    assert "кардиолог".encode() not in open(bot.db.path, "rb").read() and not bot.db.due()
    press("r:x:" + rs[0]["g"], 3); assert bot.db.reminders(1); press("r:x:" + rs[0]["g"]); assert not bot.db.reminders(1)
    bot.db.visit_add(1, "завтра: ЛОР", [1]); r = bot.db.due(); assert bot.db.dec(r[0]["body"])["t"] == "завтра: ЛОР"

def test_consent_is_remembered():
    press("ok"); bot.S.clear(); fake("Сколько лет?"); assert all_text(say("болит колено")) == "Сколько лет?"
    u = upd(1); asyncio.run(bot.wipe(u, CTX)); assert say("болит").effective_message.reply_photo.called

def test_reminder_and_owner():
    bot.db.remind(1, 0); assert len(bot.db.due()) == 1 and not bot.db.due()
    u = upd(1, "/give 1 500"); asyncio.run(bot.owner(u, N(args=["1", "500"]))); assert bot.db.user(1)["credits"] == 0
    u = upd(9, "/give 1 500"); asyncio.run(bot.owner(u, N(args=["1", "500"]))); assert bot.db.user(1)["credits"] == 500
def test_build(): bot.build("1:abc")

def test_profile():
    b = MagicMock(id=5)
    b.get_my_name = AsyncMock(return_value=N(name="x")); b.set_my_name = AsyncMock(side_effect=RuntimeError)
    b.get_my_short_description = AsyncMock(return_value=N(short_description=bot.ABOUT_SHORT)); b.set_my_short_description = AsyncMock()
    b.get_my_description = AsyncMock(return_value=N(description="")); b.set_my_description = AsyncMock()
    b.set_my_profile_photo = AsyncMock()
    asyncio.run(bot.profile(b)); asyncio.run(bot.profile(b)); assert b.set_my_profile_photo.await_count == 1
    assert b.set_my_description.called and b.set_my_profile_photo.called and all(c.kwargs.get("language_code") == "en" for c in b.set_my_short_description.call_args_list)
    assert len(bot.ABOUT_SHORT) <= 120 and len(bot.ABOUT_LONG) <= 512
    assert len(bot.ABOUT_LONG.encode('utf-16-le')) // 2 <= 512 and len(bot.HELLO) <= 1024
    for w in ("медкарт", "напомин", "дневник", "голосов", "анализ", "симптом", "снимк", "лекарств", "вопросы", "срочност"):  # каждая возможность названа ровно в одном из двух сообщений
        assert (w in bot.ABOUT_LONG.lower()) != (w in bot.HELLO.lower()), w


# --- кабинет на сайте
def site(f):
    """Прогон настоящего HTTP-сервера кабинета."""
    import web; from aiohttp.test_utils import TestClient, TestServer
    async def go():
        web.B, web.TG, web.URL = bot, N(send_message=AsyncMock(), username="x_bot"), "http://t/doctor"; web.codes.clear(); web.fails.clear(); web.W.clear()
        async with TestClient(TestServer(web.app())) as c:
            async def post(p, d=None, **k):
                r = await c.post("/doctor/api/" + p, headers={"X-Doctor": "1", **k.pop("h", {})}, **({"json": d or {}} if "data" not in k else k)); return r.status, await r.json()
            async def get(p): r = await c.get("/doctor/api/" + p); return r.status, (await r.json() if "json" in r.content_type else await r.read())
            async def enter(uid=1): return await post("login", {"code": web.new_code(uid, "Аня")})
            async def wait():
                for _ in range(200):
                    d = (await get("feed"))[1]
                    if not d["busy"]: return d
                    await asyncio.sleep(0.01)
            await f(N(c=c, post=post, get=get, enter=enter, wait=wait, web=web))
    asyncio.run(go())

def test_site_login_once_and_guard():
    async def f(x):
        assert (await x.get("me"))[0] == 401 and (await x.get("card/pdf"))[0] == 401
        code = x.web.new_code(1, "Аня"); assert (await x.post("peek", {"code": code[:4] + "-" + code[4:].lower()}))[1]["name"] == "Аня"
        r = await x.c.post("/doctor/api/login", json={"code": code}); assert r.status == 403                                    # без своего заголовка
        r = await x.c.post("/doctor/api/login", json={"code": code}, headers={"X-Doctor": "1", "Origin": "https://evil.ru"}); assert r.status == 403
        assert (await x.post("login", {"code": code}))[0] == 200 and (await x.post("login", {"code": code}))[0] == 400            # код одноразовый
        assert (await x.get("me"))[1]["name"] == "Аня" and x.web.TG.send_message.called
        raw_ = open(bot.db.path, "rb").read(); tok = next(iter(x.c.session.cookie_jar)).value; assert tok.encode() not in raw_
        assert (await x.post("login", {"code": x.web.new_code(2, "чужой")}))[0] == 400                                            # закрытый тест
        bot.db.web_out(1); assert (await x.get("me"))[0] == 401
        for _ in range(200): await x.post("peek", {"code": "ZZZZZZZZ"})
        assert (await x.post("peek", {"code": "ZZZZZZZZ"}))[0] == 429
    site(f)

def test_site_consent_chat_and_report():
    async def f(x):
        await x.enter(); assert (await x.post("say", {"text": "болит"}))[0] == 403 and (await x.get("card"))[0] == 403
        assert (await x.post("button", {"d": "okd"}))[0] == 400; await x.post("button", {"d": "ok"}); assert not (await x.get("me"))[1]["consent"]
        await x.post("button", {"d": "okd"}); assert (await x.get("me"))[1]["consent"]
        fake("Сколько **лет**? [[ГОТОВО]]"); await x.post("say", {"text": "давит в груди <b>"}); d = await x.wait(); t = [i["text"] for i in d["items"]]
        assert "давит в груди <b>" in t and bot.core.URGENT in t and "Сколько <b>лет</b>?" in t
        assert (await x.post("button", {"d": "cxy:1"}))[0] == 400                                                              # чужую кнопку нажать нельзя
        fake("[[РАЗБОР]]\n**Что это** анализ"); await x.post("button", {"d": "quick", "t": "Быстрая"}); d = await x.wait()
        assert bot.db.user(1)["credits"] == 30 and any("Что это" in i["text"] for i in d["items"]) and bot.S[1].report           # та же беседа, что в Telegram
        fake(RuntimeError("x")); await x.post("say", {"text": "ещё"}); await x.post("button", {"d": "rx"}); await x.wait(); assert bot.db.user(1)["credits"] == 30
    site(f)

def test_site_files_and_pdf():
    async def f(x):
        await x.enter(); await x.post("button", {"d": "ok"}); await x.post("button", {"d": "okd"})
        from PIL import Image; b = io.BytesIO(); Image.new("RGB", (300, 400), "white").save(b, "JPEG")
        assert (await x.post("file", data=b.getvalue(), h={"X-Name": "%D0%B0.jpg"}))[0] == 200 and len(bot.S[1].pending) == 1 and bot.S[1].files[0]["name"] == "а.jpg"
        assert (await x.post("file", data=b"<html>", h={"X-Name": "a.jpg"}))[0] == 400
        assert (await x.post("file", data=b"x" * 15_100_000))[0] == 413
        bot.S[1].report, bot.S[1].kind = "**Главное** x", "deep"; x.web.feed(1).data.add("pdf"); await x.post("button", {"d": "pdf"}); d = await x.wait(); k = d["items"][-1]["blob"]
        s_, body = await x.get("blob/" + k); assert s_ == 200 and body[:4] == b"%PDF"
        await x.post("logout"); await x.enter(3); assert (await x.get("blob/" + k))[0] == 404                                    # чужой файл не отдаём
    site(f)

def test_site_card_diary_remind_pay():
    async def f(x):
        await x.enter(); await x.post("button", {"d": "ok"}); await x.post("button", {"d": "okd"})
        assert (await x.get("card"))[1]["open"] is False and (await x.post("card", {"act": "open"}))[0] == 400
        o = bot.db.new_order(1, "pro", 790, "yoo"); bot.db.bind(o, "e"); bot.db.paid(o, pay.ITEMS)
        assert (await x.post("card", {"act": "open"}))[0] == 200
        did = bot.db.add_doc(1, {"title": "ОАК", "category": "labs", "measurements": [{"name": "Hb", "value": "120", "unit": "г/л", "ref": "120-140"}]}, "разбор <i>", [{"name": "a.jpg", "mime": "image/jpeg", "data": "/9j/AA=="}])
        c = (await x.get("card"))[1]; assert c["docs"][0]["title"] == "ОАК" and c["trends"][0]["v"][0][1] == 120
        d = (await x.get(f"card/{did}"))[1]; assert "&lt;i&gt;" in d["report"] and (await x.get(f"card/{did}/file/0"))[0] == 200 and (await x.get("card/pdf"))[1][:4] == b"%PDF"
        assert (await x.post("card", {"act": "add", "name": "Мама"}))[0] == 200 and not (await x.get("card"))[1]["docs"]
        assert (await x.get("diary"))[1]["open"] is False; await x.post("diary", {"act": "open"})
        r = (await x.post("diary", {"act": "add", "k": "bp", "text": "190/125"}))[1]; assert "высокое" in r["warn"] and (await x.get("diary"))[1]["rows"][0]["s"] == "190/125"
        assert (await x.post("diary", {"act": "add", "k": "bp", "text": "привет"}))[0] == 400 and (await x.get("diary/pdf"))[0] == 200
        assert (await x.post("remind", {"act": "visit", "text": "завтра в 23:50 ЛОР"}))[0] == 200; g = (await x.get("remind"))[1]["list"]; assert "ЛОР" in g[0]["t"]
        await x.post("remind", {"act": "del", "g": g[0]["g"]}); assert not (await x.get("remind"))[1]["list"]
        assert (await x.post("pay", {"item": "plus", "by": "yoo"}))[0] == 400 and (await x.get("pay/" + o))[1]["state"] == "paid"
        await x.post("logout"); await x.enter(3); assert (await x.get("pay/" + o))[0] == 404; await x.post("button", {"d": "ok"}); await x.post("button", {"d": "okd"}); assert (await x.get(f"card/{did}"))[0] == 404
        await x.post("logout"); await x.enter(); await x.post("forget"); assert not bot.db.profiles(1) and (await x.get("me"))[0] == 401
    site(f)

def test_site_pages_and_bot_code():
    async def f(x):
        for p, t in (("app", "html"), ("app.js", "javascript"), ("app.css", "css"), ("robot.webp", "webp"), ("manifest.json", "json")):
            r = await x.c.get("/doctor/" + p); assert r.status == 200 and t in r.content_type and "default-src 'none'" in r.headers["Content-Security-Policy"], p
        assert (await x.c.get("/doctor/..%2fbot.py")).status == 404 and (await x.c.get("/doctor/web.py")).status == 404
        bot.db.user(1); bot.db.set(1, "terms", bot.legal.VER); u = upd(1); await bot.cmd_site(u, CTX); m = u.effective_message.reply_text.call_args
        c = m.kwargs["reply_markup"].inline_keyboard; assert c[0][0].web_app.url.endswith("/doctor/app"); c = c[1][0].url.split("#")[1]; assert (await x.post("login", {"code": c}))[0] == 200
        u = upd(1); CTX.args = ["web"]; await bot.start(u, CTX); CTX.args = []; assert "Код вводить не нужно" in all_text(u)
    site(f)


# --- Таиланд
def test_thai_numbers_do_not_touch_lab_values():
    f = lambda x: bot.core.sos_fit(x, "th")
    assert "1669" in f(core.URGENT) and "103" not in f(core.URGENT) and "112" not in f(core.CRISIS)
    assert f("Гемоглобин 103 г/л, норма 112-140. Звоните 103.") == "Гемоглобин 103 г/л, норма 112-140. Звоните 1669."
    for k, v in (("bp", [190, 125]), ("bp", [85, 50]), ("sugar", [3]), ("sugar", [16]), ("temp", [39.6]), ("temp", [34]), ("pain", [9])): x = f(diary.alarm(k, v)); assert "1669" in x and "103" not in x, x

def test_country_and_foreign_documents():
    press("ok"); assert "Где вы сейчас" in all_text(press("geo")); u = press("geo:th"); assert "1669" in all_text(u) and bot.db.user(1)["country"] == "th"
    bot.S[1].pending = [{"type": "text", "text": "Документ пациента:\nผลเลือด"}]
    cr = fake("[[РАЗБОР]]\n**Перевод** Гемоглобин (Hb): 103 г/л"); u = press("thai"); sysm = cr.call_args.kwargs["messages"][0]["content"]                 # старая кнопка ведёт в обычную расшифровку
    assert "Гемоглобин" in all_text(u) and "1669" in sysm and "**Перевод**" in sysm and "2569" in sysm and bot.db.user(1)["credits"] == 30 and bot.S[1].kind == "quick"
    press("geo"); assert "Норвегия" in all_text(say("Норвегия")) and bot.db.user(1)["country"] == "*Норвегия"; fake("ok?"); cr = fake("x"); say("болит голова"); assert "Норвегия" in cr.call_args.kwargs["messages"][0]["content"]
    press("geo"); say("тайланд"); assert bot.db.user(1)["country"] == "th"; press("geo:ru"); cr = fake("x"); say("болит голова"); assert "1669" not in cr.call_args.kwargs["messages"][0]["content"]
    press("geo"); assert "Не понял" in all_text(say("1")) and bot.db.user(1)["country"] == "ru"

def test_geo_table():
    import geo; from zoneinfo import ZoneInfo
    for c, v in geo.C.items(): ZoneInfo(v[3]); assert re.fullmatch(r"\d{3,4}|103 или 112", v[2]) and geo.name(c) and not CYR.search(geo.name(c, True, True)), c
    assert geo.find("США") == "us" and geo.find("Germany") == "de" and geo.valid("*Кабо-Верде") and not geo.valid("<b>") and not geo.valid("zz")
    f = core.sos_fit; assert "звоните 998" in f("Звоните 103 или 112.".lower(), "ae") and "местному номеру" in f(core.URGENT, "*Норвегия") and f(core.URGENT, "ru") == core.URGENT
    i18n.enter({"country": "tr"}); assert i18n.zone_label() == "UTC+3"; i18n.enter({"country": "de"}); assert i18n.zone_label() in ("UTC+1", "UTC+2"); i18n.enter({}); assert i18n.zone_label().startswith("Москва")
    assert core.is_urgent("Срочно звоните 998") and not core.is_urgent("Ферритин 120 нг/мл, гемоглобин 112 г/л, норма 103 г/л")

def test_analog_in_other_country():
    press("ok"); assert "В какой стране" in all_text(press("th:drug")); u = press("geo:tr"); assert "осталось 3 из 3" in all_text(u) and bot.S[1].wait == "drug"
    ok = "https://www.titck.gov.tr/x"; fake(DRUGJ); r = web_resp([prod("BRUFEN TR", "ibuprofen", "200 mg", ok)], urls=[ok]); x = json.loads(r.output_text); x["card"] = "Şu etken maddeli ilaca ihtiyacım var: {MED}."; r.output_text = json.dumps(x)
    bot.ai.responses = N(create=AsyncMock(return_value=r)); t = all_text(say("нурофен")); k = bot.ai.responses.create.call_args.kwargs
    assert "BRUFEN TR" in t and "Турция" in t and "Şu etken maddeli ilaca ihtiyacım var: <b>ibuprofen 200 mg</b>" in t and "тайск" not in t.lower() and "ยา" not in t and "in Turkey" in k["instructions"] and k["tools"][0]["user_location"]["country"] == "TR" and bot.db.user(1)["drugs"] == 1
    fake(DRUGJ); bot.ai.responses = N(create=AsyncMock(side_effect=RuntimeError)); press("geo:drug"); press("geo:*Норвегия"); assert "не списан" in all_text(say("нурофен")) and bot.db.user(1)["drugs"] == 1

def test_local_bot_changes_only_static_number(monkeypatch):
    sent = []
    async def base(self, chat_id, text, *a, **k): sent.append(text)
    monkeypatch.setattr(bot.ExtBot, "send_message", base); b = bot.build("1:x").bot; assert isinstance(b, bot.LocalBot)
    bot.db.user(1); bot.db.set(1, "country", "th"); asyncio.run(b.send_message(1, "Hb 103. " + core.URGENT)); asyncio.run(b.send_message(3, core.URGENT))
    assert sent[0].startswith("Hb 103. ") and "1669" in sent[0] and "103 или 112" in sent[1]

import thai
def _find(names, amount, form="", latin=""): return thai.search([{"names": names, "amount": amount}], form, latin)
def test_drug_search_exact_and_safe():
    r = _find(["ibuprofen"], "200 mg", "tablet", "Nurofen"); assert thai.brands(r["exact"], "Nurofen")[0][0].startswith("NUROFEN") and all(x["comp"] == "ibuprofen 200 mg" for x in r["exact"])
    assert not any("pseudoephedrine" in x["comp"] for x in r["exact"] + r["near"])             # сочетания не выдаём за одно вещество
    r = _find(["metoprolol succinate"], "47.5 mg", "prolonged"); assert not r["exact"] and r["near"]          # соль не указана: не точное совпадение
    r = _find(["prednisone"], "5 mg", "tablet"); assert all("prednisolone" not in x["comp"] for x in r["exact"] + r["near"])
    assert not _find(["metamizole sodium"], "500 mg")["exact"] and _find(["metamizole sodium"], "500 mg")["missing"]
    r = _find(["ibuprofen"], "100 mg/5 mL", "liquid"); assert r["exact"] and all(x["form"] in ("liquid", "drops", "powder") for x in r["near"])
    assert _find(["clotrimazole"], "1 %", "cream")["exact"] and _find(["omeprazole"], "20 mg", "capsule")["exact"]
    assert "ibuprofen" in _find(["drotaverine"], "40 mg", "tablet", "Nurofen")["clash"] and not _find(["ibuprofen"], "", "", "Nurofen")["clash"]

def test_drug_strength():
    f = thai.strength; assert thai.same(f("1 g"), f("1000 мг")) and thai.same(f("1 g/100 g"), f("1%")) and thai.same(f("250 mg/5 mL"), f("50 mg/1 mL")) and thai.same(f("0.05 mg"), f("50 мкг"))
    assert not thai.same(f("50 mg"), f("50 mcg")) and not thai.same(f("50 mg"), f("50 mg/1 mL")) and f("много") is None and thai.lat("100 мкг/доза") == "100 mcg/dose"

DRUGJ = json.dumps({"found": True, "sure": True, "name": "Нурофен 200 мг", "latin": "Nurofen", "items": [{"name": "ibuprofen", "aka": [], "amount": "200 мг"}], "form": "tablet", "use": "Боль и жар", "care": "Не принимайте при язве."}, ensure_ascii=False)
def test_drug_flow_price_and_refund():
    press("ok"); bot.db.set(1, "country", "th"); bot.S[1].pending = [{"type": "text", "text": "мой анализ"}]
    for i in range(3):
        assert f"осталось {3 - i} из 3" in all_text(press("th:drug")); cr = fake(DRUGJ); t = all_text(say("нурофен 200"))
        assert "NUROFEN" in t and "ibuprofen 200 mg" in t and "ยาเม็ด" in t and "data.go.th" in t and "мой анализ" not in str(cr.call_args)
    assert bot.db.user(1)["credits"] == 50 and len(bot.S[1].pending) == 1
    assert "10 кредитов" in all_text(press("th:drug")); fake(DRUGJ); say("нурофен"); assert bot.db.user(1)["credits"] == 40
    press("th:drug"); fake(RuntimeError("x")); assert "не списан" in all_text(say("нурофен")) and bot.db.user(1)["credits"] == 40
    fake('{"found": false}'); assert "не списан" in all_text(say("абвгд")) and bot.db.user(1)["credits"] == 40 and bot.S[1].wait == "drug"
    fake(DRUGJ.replace("ibuprofen", "metamizole sodium")); assert "совпадений нет" in all_text(say("анальгин")) and bot.db.user(1)["credits"] == 40
    fake("Как дела?"); cr = fake("x"); say("а можно его при язве?"); assert "Аналог лекарства" in str(cr.call_args)

def test_drug_photo_is_not_mixed_with_tests():
    from PIL import Image
    press("ok"); bot.db.set(1, "country", "th"); press("th:drug"); b = io.BytesIO(); Image.new("RGB", (300, 200), "white").save(b, "JPEG"); u = upd(1)
    asyncio.run(bot.take_file(u, bot.S[1], b.getvalue(), "image/jpeg", "p.jpg")); assert "Фото принято" in all_text(u) and not bot.S[1].pending and not bot.S[1].files
    cr = fake(DRUGJ); assert "NUROFEN" in all_text(press("th:find")) and "image_url" in str(cr.call_args) and not bot.S[1].drug

def web_resp(products, status=("", ""), instead=(), urls=()):
    return N(output=[N(type="web_search_call", action=N(url=None, sources=[N(url=x) for x in urls]))], usage=None,
             output_text=json.dumps({"products": products, "status": {"text": status[0], "url": status[1]}, "card": "", "instead": list(instead)}))
def prod(name, sub_, dose, url, form="tablet"): return {"name": name, "substances": [{"name": sub_, "strength": dose}], "form": form, "url": url}
def test_fresh_web_keeps_only_proven():
    d = thai.read(DRUGJ); ok = "https://www.mims.com/thailand/drug/info/x"
    r = thai.fresh(d, web_resp([prod("NEWFEN", "ibuprofen", "200 mg", ok + "?utm_source=openai"), prod("NEWFEN FORTE", "ibuprofen", "400 mg", ok), prod("INVENTED", "ibuprofen", "200 mg", "https://fake.co.th/a"),
        prod("OTHER", "naproxen", "250 mg", ok), prod("SHOP", "ibuprofen", "200 mg", "https://www.lazada.co.th/p"), prod("JS", "ibuprofen", "200 mg", "javascript:alert(1)")], ("Отпускается без рецепта", "https://nowhere.th/"), urls=[ok, "https://www.lazada.co.th/p"]))
    assert [p["name"] for p in r["exact"]] == ["NEWFEN"] and [p["name"] for p in r["near"]] == ["NEWFEN FORTE"] and r["status"] is None
    h = thai.fresh_html(r); assert "href=" in h and "mims.com</a>" in h and "INVENTED" not in h
    r = thai.fresh(d, web_resp([prod("<b>x", "ibuprofen", "", ok)], urls=[ok])); assert "&lt;b&gt;x" in thai.fresh_html(r) and not r["exact"]

def test_fresh_web_flow_cache_and_failure():
    press("ok"); bot.db.set(1, "country", "th"); ok = "https://www.mims.com/thailand/x"; j = DRUGJ.replace("ibuprofen", "metamizole sodium").replace("200 мг", "500 мг")
    press("th:drug"); fake(j); rs = bot.ai.responses = N(create=AsyncMock(return_value=web_resp([prod("ANALTH", "metamizole sodium", "500 mg", ok)], urls=[ok])))
    t = all_text(say("анальгин")); assert "совпадений нет" in t and "ANALTH" in t and bot.db.user(1)["drugs"] == 1          # нашли только в интернете: поиск засчитан
    sent = str(rs.create.call_args); assert "metamizole" in sent and "анальгин" not in sent
    press("th:drug"); fake(j); bot.ai.responses = rs; say("анальгин"); assert rs.create.await_count == 1                      # второй раз из кэша
    press("th:drug"); fake(DRUGJ); bot.ai.responses = N(create=AsyncMock(side_effect=RuntimeError("x"))); u = say("нурофен")
    assert "NUROFEN" in all_text(u) and "не получилось" in all_text(u) and bot.db.user(1)["drugs"] == 3

def init_data(uid, token="1:tok", ago=0, **over):
    import hashlib, hmac, time; from urllib.parse import urlencode
    p = {"auth_date": str(int(time.time()) - ago), "query_id": "q", "signature": "s", "user": json.dumps({"id": uid, "first_name": "Аня"}, ensure_ascii=False)}
    p["hash"] = hmac.new(hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest(), "\n".join(f"{k}={p[k]}" for k in sorted(p)).encode(), hashlib.sha256).hexdigest()
    return urlencode({**p, **over})
def test_miniapp_login_and_file_ticket():
    async def f(x):
        x.web.TG.token = "1:tok"; x.web.tickets.clear()
        for d in (init_data(1, "2:evil"), init_data(1, ago=7200), init_data(1, user='{"id":3}'), "", "x", init_data(2)): assert (await x.post("tg", {"data": d}))[0] == 400
        assert (await x.get("me"))[0] == 401 and (await x.post("ticket", {"path": "/doctor/api/diary/pdf"}))[0] == 401
        assert (await x.post("tg", {"data": init_data(1)}))[0] == 200 and (await x.get("me"))[1]["name"] == "Аня"
        await x.post("tg", {"data": init_data(1)}); await x.post("button", {"d": "ok"}); await x.post("button", {"d": "okd"})
        x.web.feed(1).file(b"%PDF-1", "a.pdf", "application/pdf"); k = next(iter(x.web.feed(1).blobs))
        for p in ("/doctor/api/me", "/doctor/api/blob/../me", "https://evil.ru"): assert (await x.post("ticket", {"path": p}))[0] == 404
        url = (await x.post("ticket", {"path": "/doctor/api/blob/" + k}))[1]["url"].replace("http://t", "")
        x.c.session.cookie_jar.clear(); r = await x.c.get(url); assert r.status == 200 and await r.read() == b"%PDF-1" and "dp" not in r.cookies
        t = url.split("/")[-1]; x.web.tickets[t] = (*x.web.tickets[t][:2], 0); assert (await x.c.get(url)).status == 410
        await x.post("tg", {"data": init_data(1)}); await x.post("tg", {"data": init_data(3)}); assert (await x.post("button", {"d": "ok"}))[0] == 200 and not (await x.get("me"))[1]["consent"]   # другой аккаунт в том же Telegram
    site(f)

def order_id(call): return call.kwargs["payload"]
def pay_msg(oid, uid=1, n=90, charge="ch1", cur="XTR"):
    u = upd(uid); u.effective_message.successful_payment = N(invoice_payload=oid, currency=cur, total_amount=n, telegram_payment_charge_id=charge); asyncio.run(bot.stars_paid(u, CTX)); return u
def pre(oid, uid=1, n=90):
    q = N(invoice_payload=oid, currency="XTR", total_amount=n, from_user=N(id=uid), answer=AsyncMock()); asyncio.run(bot.pre_checkout(N(pre_checkout_query=q), CTX)); return q.answer.call_args.kwargs["ok"]
def test_stars_pay_once_and_refund(monkeypatch):
    monkeypatch.setattr(pay, "TG_ALL", False)
    CTX.bot.send_invoice, CTX.bot.refund_star_payment = AsyncMock(), AsyncMock(); press("ok")
    t = all_text(press("bal")); assert "360 ⭐" in t and "₽" not in t; press("buy:c100"); k = CTX.bot.send_invoice.call_args; oid = order_id(k)
    assert k.kwargs["currency"] == "XTR" and k.kwargs["provider_token"] == "" and k.kwargs["prices"][0].amount == 90
    assert pre(oid) and not pre(oid, uid=3) and not pre(oid, n=1) and not pre("нет")
    assert asyncio.run(pay.check(bot.db, oid)) == "pending" and not bot.db.pending() and bot.db.user(1)["credits"] == 50
    pay_msg(oid); pay_msg(oid); assert bot.db.user(1)["credits"] == 150 and not CTX.bot.refund_star_payment.called and not pre(oid)              # повтор не начисляет
    assert asyncio.run(pay.check(bot.db, oid)) == "paid"
    pay_msg(oid, charge="ch2"); pay_msg("нет", charge="ch3"); assert [c.args[1] for c in CTX.bot.refund_star_payment.call_args_list] == ["ch2", "ch3"] and bot.db.user(1)["credits"] == 150
    CTX.args = [oid]; asyncio.run(bot.refund(upd(1), CTX)); assert CTX.bot.refund_star_payment.await_count == 2                       # не владелец
    asyncio.run(bot.refund(upd(9), CTX)); asyncio.run(bot.refund(upd(9), CTX)); CTX.args = []
    assert CTX.bot.refund_star_payment.await_count == 3 and CTX.bot.refund_star_payment.call_args.args == (1, "ch1") and bot.db.user(1)["credits"] == 50
    assert "звёздами" in all_text(press("pay:yoo:c100")); press("buy:plus"); o = order_id(CTX.bot.send_invoice.call_args); pay_msg(o, n=360, charge="p"); assert bot.db.plan(1) == "plus"
    CTX.args = [o]; asyncio.run(bot.refund(upd(9), CTX)); CTX.args = []; assert bot.db.plan(1) != "plus"

def test_all_three_ways_in_telegram(monkeypatch):
    for k in ("YOO_SHOP_ID", "YOO_SECRET_KEY", "CRYPTO_PAY_API_TOKEN"): monkeypatch.setenv(k, "x")
    CTX.bot.send_invoice = AsyncMock(); press("ok"); t = all_text(press("bal")); assert "390 ₽ или 360 ⭐" in t
    u = press("buy:plus"); d = [r[0].callback_data for r in u.effective_message.reply_text.call_args.kwargs["reply_markup"].inline_keyboard]; assert d[:3] == ["pay:stars:plus", "pay:yoo:plus", "pay:crypto:plus"]
    press("pay:stars:plus"); assert CTX.bot.send_invoice.call_args.kwargs["prices"][0].amount == 360

def test_stars_in_miniapp(monkeypatch):
    monkeypatch.setattr(pay, "TG_ALL", False)
    async def f(x):
        await x.enter(); await x.post("button", {"d": "ok"}); await x.post("button", {"d": "okd"}); x.web.TG.create_invoice_link = AsyncMock(return_value="https://t.me/$abc")
        r = (await x.post("pay", {"item": "c100", "by": "stars", "tg": True}))[1]; assert r["url"] == "https://t.me/$abc" and bot.db.order(r["id"])["stars"] == 90
        assert (await x.get("pay/" + r["id"]))[1]["state"] == "pending" and (await x.post("pay", {"item": "c100", "by": "yoo", "tg": True}))[0] == 400
        assert (await x.get("me"))[1]["items"][0]["stars"] == 90
    site(f)

# --- английский
import re, i18n, visit
from datetime import datetime, timezone
CYR = re.compile("[А-Яа-яЁё]+")
class EnBot:
    """Прогоняет ответы через настоящий слой перевода и собирает, что увидит человек."""
    def __init__(s, uid=1): s.uid, s.out = uid, []
    def fit(s, text, k): k = dict(k); r = bot.LocalBot._fit(None, s.uid, text, k); m = k.get("reply_markup"); rows = getattr(m, "inline_keyboard", None) or getattr(m, "keyboard", None) or (); s.out += [r or ""] + [b.text for row in rows for b in row]
    def upd(s, text=None):
        u = upd(s.uid, text); m = u.effective_message
        async def rt(t, **k): s.fit(t, k); return N(photo=[])
        async def rp(p=None, **k): s.fit(k.get("caption"), k); return N(photo=[])
        m.reply_text, m.reply_photo, m.reply_document = rt, rp, rp; return u
    def press(s, d): u = s.upd(); u.callback_query.data = d; asyncio.run(bot.on_button(u, CTX)); return s.take()
    def say(s, t): asyncio.run(bot.on_text(s.upd(t), CTX)); return s.take()
    def take(s): r, s.out = "\n".join(s.out), []; x = CYR.findall(r.replace("Русский", "").replace("Язык / ", "")); assert not x, (x, r[:1500]); return r
def test_english_has_no_russian_left(monkeypatch):
    for k in ("YOO_SHOP_ID", "YOO_SECRET_KEY", "CRYPTO_PAY_API_TOKEN"): monkeypatch.setenv(k, "x")
    async def note(uid, t, **k): e.fit(t, k)
    bot.ASK_LANG = True; e = EnBot(); CTX.bot.send_invoice = AsyncMock(); monkeypatch.setattr(CTX.bot, "send_message", note)
    u = e.upd(); u.callback_query = None; asyncio.run(bot.start(u, CTX)); e.out = [x for x in e.out if "Выберите" not in x]; assert "English" in "".join(e.out); e.out = []
    assert "free" in e.press("lang:en").lower() and bot.db.user(1)["credits"] == 50
    for d in ("terms", "l:offer", "l:priv", "l:cons"): e.press(d)
    assert "USA" in e.press("ok") and "bothering" in e.press("okd")
    assert "What is bothering you" in e.say("🩺 Start a visit")
    for t in [i18n.tr(x, "en") for x in (bot.UPLOAD, bot.CARD, bot.BAL, bot.PDF, bot.ABOUT, bot.PREP, bot.RX, bot.DIARY, bot.REM, bot.ANALOG)]: assert t != "x" and e.say(t)
    cr = fake("[[ГОТОВО]] How old are you?"); t = e.say("I have chest pain"); assert "911" in t and "LANGUAGE" in cr.call_args.kwargs["messages"][0]["content"]
    fake("[[РАЗБОР]]\n**Summary** iron deficiency [[РЕЦЕПТ]]"); t = e.press("sure"); assert "valid prescription" in t and "Second check" in t; e.press("pdf")
    o = bot.db.new_order(1, "pro", 790, "yoo"); bot.db.bind(o, "z"); bot.db.paid(o, pay.ITEMS); asyncio.run(bot.paid_note(CTX.bot, bot.db.order(o))); e.take()
    fake(json.dumps({"title": "Blood test", "date": "", "category": "labs", "summary": "Low iron", "attention": ["Ferritin"], "measurements": [{"name": "Ferritin", "value": "9", "unit": "ng/mL", "ref": "10-120"}], "meds": ["Iron"]}))
    for d in ("save", "mk:me", "copen", "card", "csum", "ctrend", "cmeds", "cl", "cfind", "cexp", "cprof", "cpadd", "cauto", "cdel", "cd:1", "cr:1", "co:1", "cx:1", "copen", "cprof"): e.press(d)
    for d in ("d:open", "d:menu", "d:bp"): e.press(d)
    assert "very high" in e.say("190/125 80"); e.press("d:sugar"); assert "5.6 mmol/L" in e.say("100 mg/dL fasting"); e.press("d:temp"); assert "38 °C" in e.say("100.4"); e.press("d:pain"); e.say("9 back"); e.press("d:sugar"); assert "Low blood sugar" in e.say("54 mg/dl")
    for d in ("d:menu", "d:chart", "d:pdf", "d:pop", "d:clear", "d:cleary", "rem"): e.press(d)
    assert "time zone" in e.press("r:visit"); assert "UTC+7" in e.press("z:420"); t = e.say("tomorrow at 3 pm cardiologist"); assert "15:00" in t and "cardiologist" in t and "UTC+7" in t
    for d in ("rem", "r:check", "rd:7", "bal", "buy:plus", "pay:stars:plus", "geo", "geo:more", "geo:own", "geo:tr", "th:doc", "geo:us", "goprep", "q", "new"): e.press(d)
    e.press("geo:th"); fake("ok?"); assert "1669" in e.say("I can't breathe") and "911" not in e.say("severe chest pain"); e.press("new")
    ok = "https://www.mims.com/x"; e.press("th:drug"); cr = fake(DRUGJ.replace("Нурофен 200 мг", "Nurofen").replace("Боль и жар", "Pain").replace("Не принимайте при язве.", "Not with an ulcer."))
    bot.ai.responses = N(create=AsyncMock(return_value=web_resp([prod("NEWFEN", "ibuprofen", "200 mg", ok), prod("N2", "ibuprofen", "400 mg", ok)], ("Sold in pharmacies.", ok), urls=[ok])))
    t = e.say("nurofen"); assert "Same ingredient, strength and form" in t and "NEWFEN" in t and "English" in str(cr.call_args) and "English" in bot.ai.responses.create.call_args.kwargs["instructions"]
    for form in thai.FORMS: i18n.LANG.set("en"); assert not CYR.search(i18n.tr(thai.FORMS[form][0])), form
    e.press("th:drug"); fake(DRUGJ.replace("ibuprofen", "metamizole sodium").replace("Нурофен 200 мг", "Analgin").replace("Боль и жар", "").replace("Не принимайте при язве.", "").replace('"form": "tablet"', '"form": "eye_drops"')); assert "No match" in e.say("analgin"); e.press("th:drug")
    fake(DRUGJ.replace("Нурофен 200 мг", "N").replace("Боль и жар", "").replace("Не принимайте при язве.", "").replace('"form": "tablet"', '"form": "eye_drops"')); assert "Available only in another form" in e.say("n eye drops")
    e.press("l:del"); e.press("l:dely"); bot.ASK_LANG = False

def test_english_dates():
    i18n.LANG.set("en"); now = datetime(2026, 12, 28, 12, 0, tzinfo=i18n.tz())
    for t, want in (("January 15 at 10:30 cardiologist", "01-15 10:30"), ("15 Jan 3pm dentist", "01-15 15:00"), ("tomorrow at 9 am blood test", "12-29 09:00"), ("next Friday 12:15 pm dr Smith", "01-01 12:15"), ("Jan 3 at noon", "01-03 12:00"), ("March 2, 2027 8 am eye doctor", "03-02 08:00")):
        r = visit.parse(t, now); assert r and r[1] and r[0].strftime("%m-%d %H:%M") == want, (t, r)
    assert visit.parse("tomorrow at 9 am blood test", now)[2] == "blood test" and visit.parse("cardiologist", now) is None and visit.label(datetime(2027, 1, 15, 10, 30), True) == "January 15, Fri, 10:30"
    i18n.LANG.set("ru"); assert visit.parse("завтра в 9 сдать кровь", now)[2] == "сдать кровь"

def test_english_danger():
    for t in ("chest pain for 20 minutes", "my chest hurts", "I can't breathe", "short of breath", "my left arm is numb", "she fainted", "vomiting blood", "swollen tongue", "face drooping", "took an overdose"): assert core.is_danger(t), t
    for t in ("knee pain", "no chest pain", "low ferritin", "chest x-ray results", "I had no fainting"): assert not core.is_danger(t), t
    assert core.is_crisis("I want to die") and core.is_urgent("Call 911 now") and core.is_urgent("Call your local emergency number")

def test_english_site():
    import web
    assert not CYR.search(re.sub(r"\\u04..", "", web.APP["en"]["app.js"])) and not CYR.search(web.APP["en"]["app.html"]), CYR.findall(web.APP["en"]["app.js"])[:20]
    async def f(x):
        for h, want in (({"Accept-Language": "en-US"}, "'en'"), ({"Accept-Language": "ru-RU,en;q=0.5"}, "'ru'"), ({"Accept-Language": "th"}, "'en'")): assert "const LNG=" + want in await (await x.c.get("/doctor/app.js", headers=h)).text()
        await x.enter(); bot.db.user(1, 50); assert (await x.post("country", {"lang": "en", "tz": 420}))[0] == 200 and "const LNG='en'" in await (await x.c.get("/doctor/app.js")).text()
        await x.post("button", {"d": "ok"}); await x.post("button", {"d": "okd"}); m = (await x.get("me"))[1]; assert m["zone"] == "UTC+7" and m["credits"] == 50 and not CYR.search(json.dumps(m, ensure_ascii=False).replace("Аня", ""))
        o = bot.db.new_order(1, "pro", 790, "yoo"); bot.db.bind(o, "e"); bot.db.paid(o, pay.ITEMS); await x.post("card", {"act": "open"}); await x.post("diary", {"act": "open"}); await x.post("diary", {"act": "add", "k": "bp", "text": "190/125"}); assert "January 15" in str((await x.post("remind", {"act": "visit", "text": "January 15 at 10:30 cardiologist"}), await x.get("remind")))
        for k in ("prep", "rx", "drug"): await x.post("ask", {"kind": k})
        for p in ("card", "diary", "remind", "feed", "legal/offer", "legal/priv", "legal/cons"): r = json.dumps((await x.get(p))[1], ensure_ascii=False); assert not CYR.search(r), (p, CYR.findall(r)[:9])
        r = await x.post("pay", {"item": "no", "by": "x"}); assert not CYR.search(str(r)), r
    site(f)

def test_new_person_keeps_gift_and_language():
    async def f(x):
        x.web.TG.token = "1:tok"; await x.post("tg", {"data": init_data(1)}); assert (await x.get("me"))[1]["lang"] == ""
        await x.post("country", {"lang": "en"}); m = (await x.get("me"))[1]; assert m["lang"] == "en" and m["credits"] == 50
    site(f)
    asyncio.run(bot.LocalBot._fit(None, 3, "x", {}) and asyncio.sleep(0)); assert bot.db.prefs(3) == {} and bot.db.user(3, 50)["credits"] == 50      # отправка сообщения не создаёт человека без подарка

# --- сайт без Telegram
def test_landing_pages(monkeypatch):
    async def f(x):
        web = x.web; ru = {"Accept-Language": "ru"}
        r = await x.c.get("/doctor/", headers=ru); t = await r.text(); csp = r.headers["Content-Security-Policy"]
        assert r.status == 200 and "С чем можно прийти" in t and '"/doctor/robot.webp"' in t and "/doctor/app?l=ru" in t and "<!--" not in t and "unsafe-inline'; img" in csp and "'sha256-" in csp and "noindex" in r.headers["X-Robots-Tag"]
        r = await x.c.get("/doctor/", headers={"Accept-Language": "en"}, allow_redirects=False); assert r.status == 302 and r.headers["Location"].endswith("/en")
        t = await (await x.c.get("/doctor/en")).text(); assert "What you can bring" in t and "360 ⭐" in t and not CYR.search(t.replace("Русский", ""))
        for a in set(re.findall(r'/doctor/[\w\-]+\.(?:webp|png|woff2)', t)): assert (await x.c.get(a)).status == 200, a
        assert "Disallow: /\n" in await (await x.c.get("/robots.txt")).text()
    site(f)
    import web
    for k, v in (("URL", "https://doctor-puls.ru/doctor"), ("HOST", "doctor-puls.ru"), ("ROOT", "https://doctor-puls.ru"), ("OWN", True)): monkeypatch.setattr(web, k, v)
    monkeypatch.setattr(web, "LAND", web.landing())
    async def g(x):
        web.URL = "https://doctor-puls.ru/doctor"; own = {"Host": "doctor-puls.ru", "Accept-Language": "ru"}
        r = await x.c.get("/", headers=own); t = await r.text(); assert r.status == 200 and 'rel="canonical" href="https://doctor-puls.ru/"' in t and "X-Robots-Tag" not in r.headers
        r = await x.c.get("/doctor/app", headers=own); assert r.status == 200 and r.headers["X-Robots-Tag"] == "noindex"
        r = await x.c.get("/doctor/app?a=1", headers={"Host": "old.onrender.com"}, allow_redirects=False); assert r.headers["Location"] == "https://doctor-puls.ru/doctor/app?a=1"
        assert "sitemap.xml" in await (await x.c.get("/robots.txt", headers=own)).text() and "<loc>https://doctor-puls.ru/en</loc>" in await (await x.c.get("/sitemap.xml", headers=own)).text()
    site(g)

def test_articles_and_counter(monkeypatch):
    import web, seo
    async def f(x):
        for k in ("", *seo.ORDER):
            r = await x.c.get("/doctor/articles" + ("/" + k if k else "")); t = await r.text(); assert r.status == 200 and "/doctor/app?l=ru" in t and "noindex" in r.headers["X-Robots-Tag"] and "yandex" not in r.headers["Content-Security-Policy"], k
            for a in set(re.findall(r'(?:href|src)="(/[^"]*)"', t)): assert (await x.c.get(a, headers={"Accept-Language": "ru"})).status == 200, a
        assert (await x.c.get("/doctor/articles/nope")).status == 404
    site(f)
    for k, v in (("URL", "https://doctorpuls.ru/doctor"), ("HOST", "doctorpuls.ru"), ("ROOT", "https://doctorpuls.ru"), ("OWN", True)): monkeypatch.setattr(web, k, v)
    for k, v in (("METRIKA", "12345678"), ("YANDEX", "abc12345"), ("SCRIPT", seo.SCRIPT.replace("ym(,", "ym(12345678,"))): monkeypatch.setattr(seo, k, v)
    monkeypatch.setattr(web, "LAND", web.landing()); monkeypatch.setattr(web, "ARTS", {k: (v, web.csp_for(v)) for k, v in seo.pages(web.ROOT, True).items()})
    async def g(x):
        web.URL = "https://doctorpuls.ru/doctor"; own = {"Host": "doctorpuls.ru", "Accept-Language": "ru"}
        for p in ("/", "/articles", "/articles/nizkiy-ferritin"):
            r = await x.c.get(p, headers=own); t = await r.text(); c = r.headers["Content-Security-Policy"]
            assert "X-Robots-Tag" not in r.headers and "mc.yandex.ru" in c and "ym(12345678,'init'" in t and 'yandex-verification" content="abc12345"' in t and f'rel="canonical" href="https://doctorpuls.ru{p}"' in t, p
        assert "cookie Яндекс Метрики" in await (await x.c.get("/", headers=own)).text()
        assert (await x.c.get("/doctor/", headers={"Host": "x.onrender.com"}, allow_redirects=False)).status == 302
        for p in ("/", "/articles", "/doctor/app"): assert (await x.c.get(p, headers={"Host": "x.onrender.com", "X-Doctor-Front": "1", "Accept-Language": "ru"}, allow_redirects=False)).status == 200, p
        r = await x.c.get("/doctor/app", headers=own); assert "yandex" not in r.headers["Content-Security-Policy"] and "metrika" not in (await r.text()).lower()
        assert "<loc>https://doctorpuls.ru/articles/povyshen-ttg</loc>" in await (await x.c.get("/sitemap.xml", headers=own)).text()
    site(g)

def test_yandex_login_link_and_merge(monkeypatch):
    who = {"id": ("77", "Иван")}
    async def f(x):
        web = x.web; web.states.clear(); monkeypatch.setattr(web, "YA_ID", "id"); monkeypatch.setattr(web, "YA_KEY", "k"); monkeypatch.setattr(web, "ya_person", AsyncMock(side_effect=lambda c, v: who["id"])); web.TG.token = "1:tok"
        from urllib.parse import urlparse, parse_qs
        async def go(link=False, spoil=False):
            r = await x.post("yandex", {"link": link}); assert r[0] == 200, r; st = parse_qs(urlparse(r[1]["url"]).query)["state"][0]
            if spoil: x.c.session.cookie_jar.clear()
            return await (await x.c.get("/doctor/yandex", params={"code": "1", "state": st})).text()
        assert (await x.post("yandex", {"link": True}))[0] == 401 and "ya-fail" in await go(spoil=True) and "ya-fail" in await (await x.c.get("/doctor/yandex?code=1&state=zz")).text()
        assert "ya-closed" in await go() and not bot.db.link_uid("yandex", "77")                    # закрытый тест
        monkeypatch.setattr(bot, "OPEN", True); assert 'url=/doctor/app"' in await go(); m = (await x.get("me"))[1]; w = bot.db.link_uid("yandex", "77")
        assert w >= Store.WEB and m["credits"] == 50 and not m["tg"] and m["name"] == "Иван"; await x.post("button", {"d": "ok"}); await x.post("button", {"d": "okd"})
        o = bot.db.new_order(w, "pro", 790, "yoo"); bot.db.bind(o, "ew"); bot.db.paid(o, pay.ITEMS); await x.post("card", {"act": "open"}); await x.post("diary", {"act": "open"}); await x.post("diary", {"act": "add", "k": "bp", "text": "120/80"})
        b = bot.build("1:x").bot; await b.send_message(w, "📅 Напоминаю о визите"); assert "Напоминаю" in str((await x.get("feed"))[1]["items"]) and (await x.post("unlink"))[0] == 400
        await go(); assert bot.db.link_uid("yandex", "77") == w and (await x.get("me"))[1]["credits"] == 1050                 # второй вход: тот же человек, без второго подарка
        x.c.session.cookie_jar.clear(); await x.post("tg", {"data": init_data(1)}); await x.get("me"); assert "#more" in await go(link=True)      # из Telegram подключает тот же Яндекс
        a = bot.db.user(1); assert a["credits"] == 1050 and bot.db.plan(1) == "pro" and bot.db.link_uid("yandex", "77") == 1 and len(bot.db.diary(1)) == 1 and bot.db.prefs(w) == {} and (await x.get("me"))[1]["linked"] == ["yandex"]
        x.c.session.cookie_jar.clear(); await go(); assert (await x.get("me"))[1]["tg"]                                           # теперь Яндекс открывает кабинет Telegram
        x.c.session.cookie_jar.clear(); await x.post("tg", {"data": init_data(3)}); await x.get("me"); assert "ya-busy" in await go(link=True) and bot.db.link_uid("yandex", "77") == 1
    site(f)

def test_mail_account(monkeypatch):
    async def f(x):
        web, A = x.web, {"mail": " Anna@Mail.ru ", "pw": "sinij-kit-42"}; web.tries.clear(); web.gifts.clear(); web.TG.token = "1:tok"; out = lambda: x.c.session.cookie_jar.clear()
        assert (await x.post("join", A))[0] == 403; monkeypatch.setattr(bot, "OPEN", True)                          # закрытый тест
        for b in ({"mail": "anna", "pw": "sinij-kit-42"}, {"mail": "a@b.ru", "pw": "short"}, {"mail": "a@b.ru", "pw": "12345678"}, {"mail": "a@b.ru", "pw": "aaaaaaaaa"}): assert (await x.post("join", b))[0] == 400, b
        s, r = await x.post("join", A); w = bot.db.link_uid("mail", "anna@mail.ru"); assert s == 200 and r["gift"] == 50 and re.fullmatch(r"(\w{4}-){3}\w{4}", r["code"]) and w >= Store.WEB
        with bot.db.db() as c: raw = str([tuple(v) for v in c.execute("SELECT * FROM passwords")]); assert "sinij" not in raw and r["code"] not in raw and r["code"].replace("-", "") not in raw
        m = (await x.get("me"))[1]; assert m["credits"] == 50 and not m["tg"] and m["email"] == "anna@mail.ru" and not m["consent"] and (await x.post("say", {"text": "болит"}))[0] == 403
        await x.post("button", {"d": "ok"}); await x.post("button", {"d": "okd"}); assert (await x.get("me"))[1]["consent"]
        assert (await x.post("card", {"act": "open"}))[0] in (200, 400); out(); assert (await x.post("join", A))[0] == 400 and (await x.get("me"))[0] == 401
        assert (await x.post("enter", {**A, "pw": "ne-tot-parol"}))[0] == 400 and (await x.post("enter", {"mail": "net@mail.ru", "pw": "x"}))[1] == (await x.post("enter", {**A, "pw": "x"}))[1]
        assert (await x.post("enter", A))[0] == 200 and (await x.get("me"))[1]["credits"] == 50
        assert (await x.post("password", {"mail": "anna@mail.ru", "old": "net", "pw": "novyj-parol-7"}))[0] == 400; s, r2 = await x.post("password", {"mail": "anna@mail.ru", "old": A["pw"], "pw": "novyj-parol-7"}); assert s == 200 and (await x.get("me"))[0] == 200
        out(); assert (await x.post("enter", A))[0] == 400 and (await x.post("reset", {**A, "code": r["code"]}))[0] == 400                    # прежние пароль и код больше не действуют
        s, r3 = await x.post("reset", {**A, "code": r2["code"].lower()}); assert s == 200 and r3["code"] != r2["code"] and (await x.get("me"))[1]["email"]; out(); assert (await x.post("reset", {**A, "code": r2["code"]}))[0] == 400
        o = bot.db.new_order(w, "pro", 790, "yoo"); bot.db.bind(o, "em"); bot.db.paid(o, pay.ITEMS)                                        # купили на сайте, потом пришли из Telegram
        await x.post("tg", {"data": init_data(1)}); await x.get("me"); assert (await x.post("enter", {**A, "link": True}))[0] == 200; m = (await x.get("me"))[1]
        assert m["tg"] and m["credits"] == 1050 and m["plan"] == "pro" and m["email"] == "anna@mail.ru" and bot.db.link_uid("mail", "anna@mail.ru") == 1
        out(); assert (await x.post("enter", A))[0] == 200 and (await x.get("me"))[1]["tg"]; out()                                        # почта открывает общий кабинет
        await x.post("tg", {"data": init_data(3)}); assert (await x.post("enter", {**A, "link": True}))[0] == 400; s, q = await x.post("join", {"mail": "tri@mail.ru", "pw": "zhyolty-dom-3", "link": True}); assert s == 200 and q["code"] and bot.db.link_uid("mail", "tri@mail.ru") == 3
        out(); assert (await x.post("join", {"mail": "z@mail.ru", "pw": "zhyolty-dom-3", "link": True}))[0] == 401
        web.tries.clear()
        for i in range(8): assert (await x.post("enter", {**A, "pw": f"nn{i}"}))[0] == 400
        assert (await x.post("enter", A))[0] == 429; web.tries.clear(); web.gifts.clear(); g = []
        for i in range(5): out(); g.append((await x.post("join", {"mail": f"r{i}@mail.ru", "pw": "zelyony-les-5"}))[1]["gift"])
        assert g == [50, 50, 50, 0, 0] and (await x.get("me"))[1]["credits"] == 0                                                          # подарки роботам не раздаём
    site(f)

def test_voice_on_site():
    async def f(x):
        await x.enter(); await x.post("button", {"d": "ok"}); await x.post("button", {"d": "okd"}); fake("Давно болит? [[ГОТОВО]]"); bot.ai.audio = N(transcriptions=N(create=AsyncMock(return_value=N(text="болит колено"))))
        h = {"h": {"Content-Type": "application/octet-stream"}}; assert (await x.post("voice", data=b"<html>", **h))[0] == 400
        assert (await x.post("voice", data=b"\x1aE\xdf\xa3" + b"0" * 50, **h))[0] == 200; d = str((await x.wait())["items"]); assert "🎙 болит колено" in d and "Давно болит" in d and bot.ai.audio.transcriptions.create.call_args.kwargs["file"].name == "voice.webm"
    site(f)

# --- база в России
@pytest.fixture
def ru(tmp_path):
    """Настоящий сервер базы: отдельный процесс, шифрованное соединение."""
    import subprocess, socket, time, hashlib, ssl, pathlib
    d = tmp_path / "ru"; d.mkdir(); here = pathlib.Path(__file__).parent
    subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes", "-days", "9", "-subj", "/CN=x", "-keyout", d / "k", "-out", d / "c"], check=True, capture_output=True)
    with socket.socket() as s: s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]
    pin = hashlib.sha256(ssl.PEM_cert_to_DER_cert((d / "c").read_text())).hexdigest(); env = {**os.environ, "TOKEN": "t" * 64, "CERT": str(d / "c"), "KEYFILE": str(d / "k"), "PORT": str(port), "DATA": str(d / "data"), "CODE": str(here)}
    box = N(dir=d / "data", url=f"doctordb://{'t' * 64}@127.0.0.1:{port}/{pin}", port=port, pin=pin, p=None)
    def up():
        box.p = subprocess.Popen([sys.executable, "-B", str(here.parent / "ops/ru_db/server.py")], env=env, stdout=subprocess.DEVNULL)
        for _ in range(100):
            try: socket.create_connection(("127.0.0.1", port), 1).close(); return
            except OSError: time.sleep(.05)
    def down(): box.p.kill(); box.p.wait()
    box.up, box.down = up, down; up(); yield box; down()

def test_move_to_russia(ru, tmp_path):
    from remote import RemoteStore, StoreDown
    old = Store(tmp_path / "o" / "doctor.db", "key"); old.user(1, 50); old.open_card(1); old.add_doc(1, {"title": "Анализ", "category": "labs"}, "Гемоглобин 124", [{"name": "a.jpg", "data": "x" * 300000}]); old.visit_add(1, "врач", [1])
    with pytest.raises(StoreDown): RemoteStore(ru.url.replace(ru.pin, "0" * 64), "key", old.path).open()                       # чужой сертификат
    with pytest.raises(StoreDown): RemoteStore(ru.url.replace("tttt", "zzzz", 1), "key", old.path).open()                      # чужой токен
    assert os.path.exists(old.path)
    r = RemoteStore(ru.url, "key", old.path).open(); assert not os.path.exists(old.path) and not list((tmp_path / "o").iterdir())   # на Render копии нет
    assert r.user(1)["credits"] == 50 and r.docs(1)[0]["report"] == "Гемоглобин 124" and len(r.doc(1, 1)["files"][0]["data"]) == 300000 and dict(r.profiles(1)) == {1: "Я"} and r.used_profiles(1) == {1}
    raw_ = b"".join(p.read_bytes() for p in ru.dir.rglob("*") if p.is_file()); assert "Гемоглобин".encode() not in raw_ and b"key\n" not in raw_ and (ru.dir / "backup" / "first.db").exists()
    x = r.due()[0]; assert r.dec(x["body"])["t"] == "врач" and r.due() == []
    with pytest.raises(StoreDown): RemoteStore(ru.url, "другой", old.path).open()                                             # другой ключ не подойдёт
    h = r.hold(1, 20); assert r.user(1)["credits"] == 30; r.settle(h, False); assert r.user(1)["credits"] == 50
    with pytest.raises(NoCredits): r.hold(1, 51)
    ru.down(); ru.up(); assert r.docs(1)[0]["report"] == "Гемоглобин 124"                                                    # после перезагрузки сервер получает ключ сам
    body = json.dumps({"id": "same", "m": "give", "a": [1, 5], "k": {}}).encode(); r._send("/rpc", body); r._send("/rpc", body); r.cache.clear(); assert r.user(1)["credits"] == 55      # повтор не удваивает
    assert b'"locked"' not in r._send("/rpc", body); r.pull(str(tmp_path / "back.db")); assert Store(tmp_path / "back.db", "key").docs(1)[0]["report"] == "Гемоглобин 124"
    with pytest.raises(StoreDown): r._send("/import", b"x")                                                                 # готовую базу не затереть
    ru.down()
    with pytest.raises(StoreDown): r.docs(1)

def test_bot_works_on_russian_base(ru, tmp_path):
    from remote import RemoteStore
    bot.db = RemoteStore(ru.url, "key", tmp_path / "n" / "doctor.db").open(); assert "50" in all_text(press("ok")) or bot.db.user(1)["credits"] == 50
    fake("[[РАЗБОР]]\nФерритин низкий"); bot.S[1].pending = [{"type": "text", "text": "Документ пациента:\nx"}]; assert "Ферритин" in all_text(press("quick")) and bot.db.user(1)["credits"] == 30
    o = bot.db.new_order(1, "pro", 790, "yoo"); bot.db.bind(o, "e"); assert bot.db.paid(o, pay.ITEMS) and not bot.db.paid(o, pay.ITEMS); press("copen"); press("d:open"); press("d:bp"); say("125/80"); assert "125/80" in all_text(say(bot.DIARY)); press("rem"); press("r:visit"); assert "Записал" in all_text(say("завтра в 15:00 врач"))
    assert bot.db.plan(1) == "pro" and bot.db.stats()["paid"] == 1

def test_place_texts_follow_reality():
    import place, legal, i18n
    assert "в России" not in legal._ASK + bot.TERMS + bot.CARD_T + bot.DIARY_T and "зарубежном сервере" in legal.ask()
    a = place.fix(legal._ASK, True); assert "Медкарта и дневник хранятся в России в зашифрованном виде. Для разбора документ обрабатывает ИИ на зарубежном сервере. Удалить всё можно в любой момент." in a
    for t in (bot.TERMS, bot.CARD_T, bot.DIARY_T, bot.CARD_NOTE):
        x = place.fix(t, True); assert "в России" in x and not CYR.search(i18n.tr(x, "en", "")), CYR.findall(i18n.tr(x, "en", ""))
    for d in (legal.PRIVACY, legal.CONSENT, legal.DOCS_EN["priv"], legal.DOCS_EN["cons"]): x = place.fix(d, True); assert ("в России" in x or "in Russia" in x) and ("OpenAI" in x)
    src = open(os.path.join(os.path.dirname(bot.__file__), "..", "doctor_site", "index.html"), encoding="utf-8").read(); assert "хранятся в России" in place.fix(src, True) and "база бота тоже за рубежом" not in place.fix(src, True)
