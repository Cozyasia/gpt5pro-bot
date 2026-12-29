"""Статьи для поиска, подтверждение прав в Вебмастере и Search Console, счётчик Метрики на открытых страницах."""
import html, os, re
from pathlib import Path
DIR = Path(__file__).parent.parent / "doctor_site"
def key(name, rule):
    v = os.environ.get(name, "").strip(); return v if re.fullmatch(rule, v) else ""
YANDEX, GOOGLE, METRIKA = key("YANDEX_VERIFY", r"[\w-]{8,100}"), key("GOOGLE_VERIFY", r"[\w-]{8,100}"), key("METRIKA_ID", r"\d{5,12}")
ORDER = ("nizkiy-ferritin", "povyshennaya-soe", "povyshen-ttg", "povyshen-kholesterin", "sakhar-natoshchak", "podgotovka-k-priyomu")
NOTE = "Статья справочная и не заменяет приём врача. Не начинайте и не прекращайте лечение без врача."
CSS = """<style>.bar{background:#06202c;color:#fff;padding:0 max(5vw,16px)}.bar nav{max-width:1180px;margin:auto;display:flex;align-items:center;gap:14px;padding:12px 0}.bar img{width:auto;height:42px}.bar a{text-decoration:none}.bar b{font-size:19px}.bar a:last-child{margin-left:auto;padding:12px 0;text-decoration:underline}
main{max-width:740px;margin:auto;padding:36px 16px 64px}main h1{font-size:clamp(27px,5vw,42px)}main h2{font-size:23px;margin:36px 0 10px}main p,main ul{margin:14px 0}main ul{padding-left:22px}main li{margin:7px 0}.lead{font-size:20px}.ask{background:var(--mint);border-radius:14px;padding:24px;margin:36px 0}.ask p{margin:0 0 16px}.soft{color:var(--soft);font-size:15px}.arts{list-style:none;padding:0!important}.arts li{border-top:1px solid var(--line);margin:0;padding:18px 0}.arts a{font-weight:600;font-size:19px}</style>"""
SCRIPT = """(()=>{const K='dp-stat',go=()=>{window.ym=window.ym||function(){(ym.a=ym.a||[]).push(arguments)};ym.l=Date.now();const s=document.createElement('script');s.async=1;s.src='https://mc.yandex.ru/metrika/tag.js';document.head.append(s);ym(@,'init',{clickmap:false,trackLinks:true,accurateTrackBounce:true,webvisor:false});document.addEventListener('click',e=>{const a=e.target.closest('a');if(!a)return;if(a.host==='t.me')ym(@,'reachGoal','bot');else if(a.pathname==='/doctor/app')ym(@,'reachGoal','app')})};
let v='';try{v=localStorage.getItem(K)||''}catch(e){}if(v==='1')return go();if(v==='0')return;
const b=document.createElement('div');b.style.cssText='position:fixed;z-index:9;left:12px;right:12px;bottom:12px;max-width:560px;margin:auto;padding:16px;border-radius:14px;background:#06202c;color:#fff;border:1px solid #3fe6df;font-size:15px';b.innerHTML='<p style="margin:0 0 12px">Разрешите считать посещения через Яндекс Метрику? Она ставит cookie. В кабинете с анализами счётчика нет.</p><button type="button" class="btn" style="border:0;font:inherit;min-height:44px">Разрешить</button> <button type="button" style="min-height:44px;padding:0 16px;background:none;border:0;color:inherit;font:inherit;text-decoration:underline">Не нужно</button>';
document.body.append(b);[...b.querySelectorAll('button')].forEach((x,i)=>x.onclick=()=>{try{localStorage.setItem(K,i?'0':'1')}catch(e){}b.remove();if(!i)go()})})()""".replace("@", METRIKA)
CSP = ("script-src https://mc.yandex.ru", "img-src https://mc.yandex.ru", "connect-src https://mc.yandex.ru")
def metas(): return (f'<meta name="yandex-verification" content="{YANDEX}">' if YANDEX else "") + (f'<meta name="google-site-verification" content="{GOOGLE}">' if GOOGLE else "")
def counter(): return f"<script>{SCRIPT}</script>" if METRIKA else ""
def policy(p):
    """Разрешает адреса Метрики, только если счётчик задан."""
    if not METRIKA: return p
    p = p.replace("script-src ", CSP[0] + " ", 1).replace("img-src ", CSP[1] + " ", 1)
    return p + "; " + CSP[2]
def privacy(s):
    return s.replace("Рекламных cookie нет.", "Рекламных cookie нет.\n• На открытых страницах сайта, только если вы разрешили: cookie Яндекс Метрики, адрес страницы, сведения об устройстве и IP. Их получает ООО «ЯНДЕКС» для подсчёта посещений. В кабинете счётчика нет.") if METRIKA else s
def read(slug):
    t, d, *rest = (DIR / "articles" / f"{slug}.txt").read_text("utf-8").strip().split("\n"); out, lst, e, first = [], [], html.escape, True
    def flush():
        if lst: out.append("<ul>" + "".join(f"<li>{x}</li>" for x in lst) + "</ul>"); lst.clear()
    for x in rest:
        x = x.strip()
        if x.startswith("- "): lst.append(e(x[2:])); continue
        flush()
        if x.startswith("## "): out.append(f"<h2>{e(x[3:])}</h2>")
        elif x: out.append(f"<p{' class=lead' if first else ''}>{e(x)}</p>"); first = False
    flush(); return e(t), e(d), "".join(out)
ART = {s: read(s) for s in ORDER}
def links(base, skip=""): return '<ul class="arts">' + "".join(f'<li><a href="{base}/{s}">{t}</a><p style="margin:4px 0 0">{d}</p></li>' for s, (t, d, _) in ART.items() if s != skip) + "</ul>"
def pages(root, own):
    """Готовые страницы: пустой ключ это список статей."""
    base = "/articles" if own else "/doctor/articles"; home = "/" if own else "/doctor/"
    style = re.search(r"<style>.*?</style>", (DIR / "template.html").read_text("utf-8"), re.S)[0]; style = re.sub(r"url\(([\w-]+\.woff2)\)", r"url(/doctor/\1)", style)
    ask = '<div class="ask"><h2 style="margin-top:0">Анализ уже на руках?</h2><p>Пришлите фото или PDF. ИИ-помощник объяснит каждую цифру и подготовит вопросы врачу. Первая расшифровка бесплатно.</p><a class="btn" href="/doctor/app?l=ru#new">Расшифровать анализ</a></div>'
    def make(slug, t, d, body):
        url = f"{root}{base}" + (f"/{slug}" if slug else "")
        return (f'<!DOCTYPE html><html lang="ru"><head><meta charset="utf-8"><title>{t}</title><meta name="description" content="{d}"><meta name="viewport" content="width=device-width,initial-scale=1"><link rel="icon" href="/doctor/icon-192.png">'
            + (f'<link rel="canonical" href="{url}">' if own else "") + f'<meta property="og:type" content="article"><meta property="og:title" content="{t}"><meta property="og:description" content="{d}"><meta property="og:url" content="{url}"><meta property="og:image" content="{root}/doctor/icon-512.png">{metas()}{style}{CSS}</head><body>'
            f'<div class="bar"><nav><a href="{home}"><img src="/doctor/head.webp" alt="" width="160" height="152"></a><a href="{home}"><b>Доктор Пульс</b></a><a href="{base}">Статьи</a></nav></div><main><h1>{t}</h1>{body}<p class="soft">{NOTE} 18+. Имеются противопоказания, необходима консультация специалиста.</p></main>{counter()}</body></html>')
    out = {s: make(s, t, d, b + ask + "<h2>Читайте также</h2>" + links(base, s)) for s, (t, d, b) in ART.items()}
    out[""] = make("", "Как понять анализы: статьи", "Простыми словами о ферритине, СОЭ, ТТГ, холестерине, сахаре и подготовке к приёму врача.", links(base) + ask)
    return out
