"""Сборка сайта: цены и документы берутся из бота, чтобы не расходились. Запуск: python doctor_site/build.py"""
import os, re, sys
H = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.join(H, "..", "doctor_puls")); sys.dont_write_bytecode = True
import i18n, legal, legal_en, pay
NOTE = {"plus": "500 кредитов и медкарта на одного человека", "pro": "1000 кредитов и медкарты на всю семью"}
assert pay.ITEMS["plus"]["credits"] == 500 and pay.ITEMS["pro"]["credits"] == 1000
T = open(os.path.join(H, "template.html"), encoding="utf-8").read(); RULES = i18n.load(os.path.join(H, "en.txt")) + i18n.RULES
def make(L):
    i18n.LANG.set(L); en = L == "en"; doc = lambda k: "\n".join(legal.pages(k)).split("\n", 1)[1]
    items = "".join(f"<li><span>{v['title']}" + (f"<small>{NOTE[k]}</small>" if k in NOTE else "") + f"</span><b>{v['stars']} ⭐</b></li>" if en else f"<li><span>{v['title']}" + (f"<small>{NOTE[k]}</small>" if k in NOTE else "") + f"</span><b>{v['rub']} ₽</b></li>" for k, v in pay.ITEMS.items())
    s = T.replace("{{ITEMS}}", items)
    if en: s = i18n.tr(s, "en", "", RULES).replace('lang="ru"', 'lang="en"').replace("?start=site", "?start=site_en")
    who = legal_en.owner(legal.WHO) if en else legal.WHO
    for a, b in (("{{OFFER}}", doc("offer")), ("{{PRIV}}", doc("priv")), ("{{WHO}}", who), ("{{MAIL}}", legal.MAIL)): assert a in s; s = s.replace(a, b)
    assert "{{" not in s and not (en and re.search("[А-Яа-яЁё]", s)), re.findall("[А-Яа-яЁё]+", s)[:20]
    return s
for L, name in (("ru", "index.html"), ("en", "en.html")):
    s = make(L); open(os.path.join(H, name), "w", encoding="utf-8").write(s)
