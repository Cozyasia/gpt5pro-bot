"""Сборка сайта: цены и документы берутся из бота, чтобы не расходились. Запуск: python doctor_site/build.py"""
import os, sys
H = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.join(H, "..", "doctor_puls")); sys.dont_write_bytecode = True
import legal, pay
doc = lambda k: "\n".join(legal.pages(k)).split("\n", 1)[1]
NOTE = {"plus": "500 кредитов и медкарта на одного человека", "pro": "1000 кредитов и медкарты на всю семью"}
items = "".join(f"<li><span>{v['title']}" + (f"<small>{NOTE[k]}</small>" if k in NOTE else "") + f"</span><b>{v['rub']} ₽</b></li>" for k, v in pay.ITEMS.items())
assert pay.ITEMS["plus"]["credits"] == 500 and pay.ITEMS["pro"]["credits"] == 1000
s = open(os.path.join(H, "template.html"), encoding="utf-8").read()
for a, b in (("{{ITEMS}}", items), ("{{OFFER}}", doc("offer")), ("{{PRIV}}", doc("priv")), ("{{WHO}}", legal.WHO), ("{{MAIL}}", legal.MAIL)): assert a in s; s = s.replace(a, b)
assert "{{" not in s
open(os.path.join(H, "index.html"), "w", encoding="utf-8").write(s)
