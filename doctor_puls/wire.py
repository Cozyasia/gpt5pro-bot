"""Общее для базы в России и бота: что можно вызывать и как передаются данные."""
import base64, hashlib, sqlite3
READ = {"prefs", "user", "plan", "web_get", "accepted", "linked", "link_uid", "order", "profiles", "used_profiles"}       # можно помнить: пишет только один бот
FRESH = {"secret", "pending", "stats", "docs", "doc", "diary", "reminders", "dec"}                                                   # читают, но всегда заново
WRITE = {"join", "set_secret", "link", "unlink", "new_web", "merge", "post", "mail", "drug_web", "give", "hold", "settle", "release_all", "new_order", "bind", "cancel", "charge", "refunded", "paid", "set", "open_card",
         "add_profile", "rename", "put_draft", "take_draft", "choose", "add_doc", "del_doc", "web_add", "web_del", "web_out", "accept", "del_card", "diary_add", "diary_pop", "diary_clear", "remind", "visit_add", "remind_del", "due"}
METHODS = READ | FRESH | WRITE
def pack(v):
    if isinstance(v, bytes): return {"__b": base64.b64encode(v).decode()}
    if isinstance(v, set): return {"__s": [pack(x) for x in v]}
    if isinstance(v, dict): return {str(k): pack(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)): return [pack(x) for x in v]
    return v
def unpack(v):
    if isinstance(v, dict): return base64.b64decode(v["__b"]) if set(v) == {"__b"} else {unpack(x) for x in v["__s"]} if set(v) == {"__s"} else {k: unpack(x) for k, x in v.items()}
    return [unpack(x) for x in v] if isinstance(v, list) else v
def digest(path):
    """Отпечаток содержимого по таблицам: так сверяем базу до и после переезда."""
    c = sqlite3.connect(f"file:{path}?mode=ro", uri=True); out = {}
    try:
        if c.execute("PRAGMA integrity_check").fetchone()[0] != "ok": raise ValueError("integrity")
        for (t,) in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name").fetchall():
            h = hashlib.sha256(); n = 0
            for r in c.execute(f'SELECT * FROM "{t}" ORDER BY rowid'): h.update(repr(r).encode()); n += 1
            out[t] = [n, h.hexdigest()]
    finally: c.close()
    return out
