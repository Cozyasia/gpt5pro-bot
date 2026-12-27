"""Доктор Пульс изолирован от Neyronix: свои ключи, своя папка, выключен без токена."""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("doctor_puls_run", ROOT / "doctor_puls" / "run.py")
run = importlib.util.module_from_spec(spec); spec.loader.exec_module(run)


def _env(tmp_path, **kw):
    return {"BOT_TOKEN": "neyro", "OPENAI_API_KEY": "sk-a", "DOCTOR_DATA_DIR": str(tmp_path / "d"), "DB_PATH": "/data/subs.db", **kw}


def test_off_without_own_token(tmp_path):
    assert run.build_env(_env(tmp_path))[0] is None
    assert run.build_env(_env(tmp_path, DOCTOR_BOT_TOKEN="neyro"))[0] is None


def test_isolated_env(tmp_path):
    (tmp_path / "yookassa.env").write_text("# c\nYK_ID=1\nYK_KEY='s'\n")
    env, _ = run.build_env(_env(tmp_path, DOCTOR_BOT_TOKEN="doc", OPENAI_API_KEY="sk-or-x", OPENAI_IMAGE_KEY="sk-img", OPENAI_MODEL="old", OWNER_ID="7", RUNWAY_API_KEY="r"), str(tmp_path))
    assert env["TELEGRAM_BOT_TOKEN"] == "doc" and env["OPENAI_API_KEY"] == "sk-img"
    assert (env["YOO_SHOP_ID"], env["YOO_SECRET_KEY"], env["OWNER_ID"]) == ("1", "s", "7")
    assert env["DB_PATH"] == str(tmp_path / "d" / "doctor.db")
    assert not {"BOT_TOKEN", "OPENAI_MODEL", "RUNWAY_API_KEY"} & env.keys()


def test_card_key_is_stable(tmp_path):
    a = run.build_env(_env(tmp_path, DOCTOR_BOT_TOKEN="doc"))[0]["MEDCARD_KEY"]
    assert len(a) > 30 and a == run.build_env(_env(tmp_path, DOCTOR_BOT_TOKEN="doc"))[0]["MEDCARD_KEY"]


def test_start_script_runs_doctor_in_background():
    s = (ROOT / "ops" / "start_telegram_local.sh").read_text()
    line = next(x for x in s.splitlines() if "doctor_puls/run.py" in x)
    assert line.rstrip().endswith("&") and s.index(line) < s.index("NEYRONIX_STAGING")


def test_settings_from_secret_file(tmp_path):
    (tmp_path / "yookassa.env").write_text("YK_ID=1\nYK_KEY=s\nDOCTOR_BOT_TOKEN=low\n")
    env, _ = run.build_env(_env(tmp_path), str(tmp_path))
    assert env["TELEGRAM_BOT_TOKEN"] == "low"
    (tmp_path / "doctor.env").write_text("\ufeffDOCTOR_BOT_TOKEN = doc\nDOCTOR_OPEN_ACCESS=1\nOPENAI_API_KEY=ignored\n", encoding="utf-8")
    env, _ = run.build_env(_env(tmp_path), str(tmp_path))
    assert (env["TELEGRAM_BOT_TOKEN"], env["OPEN_ACCESS"], env["OPENAI_API_KEY"]) == ("doc", "1", "sk-a")
