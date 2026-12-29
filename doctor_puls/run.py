"""Запуск Доктора Пульса рядом с Neyronix отдельным процессом.

Берёт из окружения Neyronix только нужные ключи, остальное доктору не передаёт.
Настройки DOCTOR_* берутся из окружения или из Secret File doctor.env.
Без DOCTOR_BOT_TOKEN сразу выходит, и Neyronix работает как раньше.
"""
import os, secrets, subprocess, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
OWN = ("doctor.env", "doctor.txt", "doctor", "yookassa.env", "yookassa.txt")   # отсюда берём только DOCTOR_*
FILES = {"yoo": ("yookassa.env", "yookassa.txt", "yk.env", "yk.txt"), "crypto": ("cryptobot.env", "cryptobot.txt", "crypto_pay.env", "crypto_pay.txt")}

def secret_file(names, root="/etc/secrets"):
    out = {}
    for n in names:
        try: lines = Path(root, n).read_text("utf-8-sig").splitlines()
        except (OSError, UnicodeDecodeError): continue
        for x in lines:
            if "=" in x and not x.strip().startswith("#"):
                k, v = x.split("=", 1); out[k.strip()] = v.strip().strip("\"'")
    return out

def card_key(data, src):
    if src.get("DOCTOR_MEDCARD_KEY"): return src["DOCTOR_MEDCARD_KEY"]
    p = data / ".card_key"
    try:
        with os.fdopen(os.open(p, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as f: f.write(secrets.token_urlsafe(32))
    except FileExistsError: pass
    return p.read_text().strip()

def build_env(src, root="/etc/secrets"):
    own = {k: v for n in reversed(OWN) for k, v in secret_file([n], root).items() if k.startswith("DOCTOR_")}
    src = {**own, **{k: v for k, v in src.items() if v.strip() or k not in own}}
    token = src.get("DOCTOR_BOT_TOKEN", "").strip()
    if not token: return None, "DOCTOR_BOT_TOKEN не задан"
    if token in (src.get("BOT_TOKEN", "").strip(), src.get("TELEGRAM_BOT_TOKEN", "").strip()): return None, "DOCTOR_BOT_TOKEN совпадает с токеном Neyronix"
    yoo, cr = secret_file(FILES["yoo"], root), secret_file(FILES["crypto"], root)
    first = lambda names, extra={}: next((v for d in (src, extra) for n in names if (v := (d.get(n) or "").strip())), "")
    ai = next((v for n in ("DOCTOR_OPENAI_API_KEY", "MEDICAL_OPENAI_API_KEY", "OPENAI_API_KEY", "OPENAI_IMAGE_KEY", "OPENAI_STT_KEY", "OPENAI_TTS_KEY")
               if (v := src.get(n, "").strip()) and not v.startswith("sk-or-")), "")
    if not ai: return None, "нет официального ключа OpenAI"
    data = Path(src.get("DOCTOR_DATA_DIR") or "/data/doctor_puls"); data.mkdir(parents=True, exist_ok=True); data.chmod(0o700)
    env = {k: src[k] for k in ("PATH", "HOME", "LANG", "TZ", "SSL_CERT_FILE") if k in src}
    env.update(PYTHONUNBUFFERED="1", TELEGRAM_BOT_TOKEN=token, OPENAI_API_KEY=ai, DB_PATH=str(data / "doctor.db"), MEDCARD_KEY=card_key(data, src),
        OWNER_ID=first(["DOCTOR_OWNER_ID", "OWNER_ID"]) or "0",
        YOO_SHOP_ID=first(["YOO_SHOP_ID", "YOOKASSA_SHOP_ID", "YK_ID", "PAY_ID"], yoo), YOO_SECRET_KEY=first(["YOO_SECRET_KEY", "YOOKASSA_SECRET_KEY", "YK_KEY", "PAY_KEY"], yoo),
        YOO_RECEIPT_EMAIL=first(["YOO_RECEIPT_EMAIL", "YOOKASSA_RECEIPT_EMAIL", "YK_RECEIPT_EMAIL", "PAY_RECEIPT_EMAIL"], yoo), YOO_VAT_CODE=first(["YOO_VAT_CODE", "YK_VAT_CODE"], yoo) or "1",
        CRYPTO_PAY_API_TOKEN=first(["CRYPTO_PAY_API_TOKEN"], cr))
    dom = src.get("DOCTOR_DOMAIN", "").strip().lower(); base = (src.get("DOCTOR_SITE_URL") or (f"https://{dom}/doctor" if dom else "") or (src.get("RENDER_EXTERNAL_URL", "").rstrip("/") + "/doctor" if src.get("RENDER_EXTERNAL_URL") else "")).rstrip("/")
    if src.get("DOCTOR_WEB_PORT") and base: env.update(WEB_PORT=src["DOCTOR_WEB_PORT"], SITE_URL=base)
    for k in ("OPEN_ACCESS", "ALLOWED_IDS", "OPENAI_MODEL", "OPENAI_MODEL_CHAT", "OPENAI_MODEL_EXTRACT", "OPENAI_MODEL_CHECK", "OPENAI_MODEL_STT", "SMALL_CREDITS", "DRUG_CREDITS", "TG_PAY", "DB_REMOTE", "YANDEX_ID", "YANDEX_SECRET", "YANDEX_VERIFY", "GOOGLE_VERIFY", "METRIKA_ID", "BOT_NAME", "DAILY_LIMIT", "TOTAL_DAILY_LIMIT", "REPORT_CREDITS", "WELCOME_CREDITS", "SUPPORT_USERNAME", "LEGAL_NAME", "LEGAL_INN", "LEGAL_ADDRESS", "LEGAL_EMAIL"):
        if src.get("DOCTOR_" + k): env[k] = src["DOCTOR_" + k]
    return env, "ok"

def main():
    env, why = build_env(os.environ)
    if env is None: print("DOCTOR_PULS выключен:", why, flush=True); return
    try: Path("/proc/self/oom_score_adj").write_text("600")   # при нехватке памяти первым закроется доктор, а не Neyronix
    except OSError: pass
    try: os.nice(5)
    except OSError: pass
    print("DOCTOR_PULS запуск; оплата:", "ЮKassa" if env["YOO_SHOP_ID"] and env["YOO_SECRET_KEY"] else "-", "CryptoBot" if env["CRYPTO_PAY_API_TOKEN"] else "-", "владелец:", env["OWNER_ID"] != "0", "вход:", "открыт" if env.get("OPEN_ACCESS") == "1" else "закрытый тест", flush=True)
    wait = 5
    while True:
        t = time.time(); code = subprocess.run([sys.executable, "-u", str(HERE / "bot.py")], env=env, cwd=HERE).returncode
        wait = 5 if time.time() - t > 300 else min(wait * 2, 300)
        print(f"DOCTOR_PULS остановился (код {code}), перезапуск через {wait} с", flush=True); time.sleep(wait)

if __name__ == "__main__": main()
