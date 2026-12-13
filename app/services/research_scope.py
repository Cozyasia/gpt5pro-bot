"""Conservative scope validation for daily news reports.

Source excerpts and dates are not independently verified facts. The model
extracts candidate events; the server rejects incompatible scope, unknown
citations, and ungrounded evidence instead of presenting them as today's news.
"""
import json
import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from urllib.parse import urlsplit

NEWS=re.compile(r"новост|происшеств|news|событи",re.I)
TODAY=re.compile(r"\bсегодня\b|\btoday\b",re.I)
YESTERDAY=re.compile(r"\bвчера\b|\byesterday\b",re.I)
MOSCOW=re.compile(r"\bмоскв[ауыей]\b|\bmoscow\b",re.I)
REGION=re.compile(r"московск\w+\s+област|подмосков|moscow\s+(?:region|oblast)",re.I)
CRIME=re.compile(r"криминал|преступлен|crime|criminal",re.I)
CRIME_EVIDENCE=re.compile(r"уголовн|преступлен|мошенн|убий|краж|разбо|граб[её]ж|вымог|наркот|подозреваем|обвиняем|обвинени|задержан.{0,80}(?:подозрен|обвинен)|criminal|fraud|murder|theft|robbery|suspect|charged",re.I)

def daily_scope(query,now=None):
    if not NEWS.search(query) or not (TODAY.search(query) or YESTERDAY.search(query)):
        return None
    if TODAY.search(query) and YESTERDAY.search(query):
        return None
    now=now or datetime.now(ZoneInfo("Europe/Moscow"))
    date=(now.astimezone(ZoneInfo("Europe/Moscow")).date() - timedelta(days=1 if YESTERDAY.search(query) else 0)).isoformat()
    return {"date":date,"timezone":"Europe/Moscow","moscow_city":bool(MOSCOW.search(query) and not REGION.search(query)),"crime_only":bool(CRIME.search(query))}

def instructions(scope):
    place="Только город Москва, не Московская область, не другие города или страны." if scope["moscow_city"] else "Строго соблюдай географию запроса."
    kind="Только преступления, расследования и подозрения в преступлении. Пожар, ДТП и бытовой инцидент без подтверждённой уголовной составляющей исключи." if scope["crime_only"] else "Строго соблюдай тематику запроса."
    return (
        f"\n\nОБЯЗАТЕЛЬНЫЙ ФОРМАТ СУТОЧНОЙ СВОДКИ. Целевая дата события: {scope['date']}, часовой пояс {scope['timezone']}. "
        f"{place} {kind} Дата публикации не заменяет дату события. Если дата или место события не установлены, не угадывай. "
        "Верни только JSON-объект без Markdown: "
        '{"events":[{"event_date":"YYYY-MM-DD","location":"город события","category":"crime или other",'
        '"title":"краткий заголовок","description":"подтверждённое описание с оговорками",'
        '"source_ids":[1],"evidence":"дословный непрерывный фрагмент одного из указанных источников, подтверждающий событие"}]}. '
        "В evidence используй точную цитату из предоставленного фрагмента, не перевод и не пересказ. Цитата должна содержать дату события и, для Москвы, название города; при криминальной тематике — признак преступления. "
        "Не добавляй выводы о росте преступности по отдельным публикациям. "
        "Не добавляй URL и ссылки в текст полей. Объединяй дубли одного события. "
        'Если подходящих материалов нет, верни {"events":[]}.'
    )

def source_index(sources):
    index={}
    for block in re.split(r"(?m)(?=^\[\d+\]\s)",sources):
        m=re.match(r"^\[(\d+)\]\s+([^\n]+)",block)
        if not m:
            continue
        url=next((x[5:].strip() for x in block.splitlines() if x.startswith("URL: ")),None)
        if not url or not re.fullmatch(r"https://[^\s<>]+",url):
            continue
        try:
            u=urlsplit(url)
            if not u.hostname or u.username or u.password:
                continue
        except ValueError:
            continue
        index[int(m[1])]={"title":m[2][:400],"url":url,"body":block}
    return index

def normalized(text):
    return " ".join(text.casefold().split())

MONTHS=("января","февраля","марта","апреля","мая","июня","июля","августа","сентября","октября","ноября","декабря")
def date_anchor(evidence,source,date):
    year,month,day=map(int,date.split("-"))
    value=normalized(evidence)
    publication=next((x.split(": ",1)[-1] for x in source.splitlines() if x.startswith("Дата публикации/обновления: ")), "")
    explicit=rf"(?<!\d)(?:{year}-{month:02d}-{day:02d}|0?{day}[./]0?{month}[./]{year}|0?{day}\s+{MONTHS[month-1]}\s+{year})(?!\d)"
    if re.search(explicit,value):
        return True
    # Short Russian dates are accepted only in sources published in the same year.
    if str(year) in publication and re.search(rf"(?<!\d)0?{day}\s+{MONTHS[month-1]}\b",value):
        return True
    if date in publication and re.search(r"\bсегодня\b|\btoday\b",value):
        return True
    return False

def render_daily(output,sources,scope):
    if isinstance(output,dict):
        output=next((output.get(k) for k in ("text","answer","output","content") if isinstance(output.get(k),str)),None)
    if not isinstance(output,str):
        raise ValueError("Не удалось проверить структуру суточной сводки.")
    raw=output.strip()
    if raw.startswith(chr(96)*3):
        raw=re.sub(r"^\x60{3}(?:json)?\s*|\s*\x60{3}$","",raw,flags=re.I)
    try:
        data=json.loads(raw)
    except (ValueError,TypeError):
        raise ValueError("Модель не вернула проверяемую структуру сводки.") from None
    if not isinstance(data,dict) or not isinstance(data.get("events"),list):
        raise ValueError("Модель не вернула проверяемую структуру сводки.")
    index=source_index(sources)
    if not index:
        raise ValueError("Нет проверяемых ссылок.")
    accepted=[]
    used=set()
    seen=set()
    for item in data["events"][:30]:
        if not isinstance(item,dict) or item.get("event_date")!=scope["date"]:
            continue
        place=item.get("location")
        if not isinstance(place,str) or not place.strip():
            continue
        if scope["moscow_city"] and normalized(place) not in {"москва","г. москва","город москва","moscow","moscow, russia","москва, россия"}:
            continue
        if scope["crime_only"] and item.get("category")!="crime":
            continue
        ids=item.get("source_ids")
        if not isinstance(ids,list) or not ids or any(type(i) is not int or i not in index for i in ids):
            continue
        ids=list(dict.fromkeys(ids))
        evidence=item.get("evidence")
        if not isinstance(evidence,str) or not 15<=len(evidence)<=1000:
            continue
        if not any(normalized(evidence) in normalized(index[i]["body"]) and date_anchor(evidence,index[i]["body"],scope["date"]) and (not scope["moscow_city"] or MOSCOW.search(evidence)) for i in ids):
            continue
        if scope["crime_only"] and not CRIME_EVIDENCE.search(evidence):
            continue
        title=item.get("title")
        desc=item.get("description")
        if not isinstance(title,str) or not isinstance(desc,str) or not title.strip() or not desc.strip() or len(title)>220 or len(desc)>1800:
            continue
        if re.search(r"https?://|\[\d+\]",title+" "+desc,re.I):
            continue
        key=normalized(title)
        if key in seen:
            continue
        seen.add(key)
        used.update(ids)
        refs="".join(f"[{i}]" for i in ids)
        accepted.append(f"**{len(accepted)+1}. {title.strip()}**\n{scope['date']} · {place.strip()}\n{desc.strip()} {refs}")
    header=f"**Сводка за {scope['date']}**"
    if scope["moscow_city"]:
        header+=" · Москва"
    if not accepted:
        return header+"\n\nВ полученных материалах не удалось выделить события, одновременно соответствующие дате, месту, теме и требованиям к источникам. Это не означает, что таких событий не было."
    links="\n".join(f"[{i}] {index[i]['title']}\n{index[i]['url']}" for i in sorted(used))
    return header+"\n\n"+"\n\n".join(accepted)+"\n\nСводка ограничена найденными публикациями и не является полной статистикой.\n\n**Источники:**\n"+links
