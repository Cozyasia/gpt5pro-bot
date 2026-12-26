# -*- coding: utf-8 -*-
"""Owner-only tools for testing the paid path and refunding credits.

/paytest on|off|status  For one hour the owner is treated as an ordinary paying
                        customer: no unlimited access, no free daily quota.
                        In-memory only, so a restart always ends it.
/grant <credits> [user_id]
                        Adds credits to a wallet and writes an audit row to
                        credit_ledger (status 'admin_grant') in the same
                        transaction.
"""
from __future__ import annotations

import json
import sqlite3
import sys
import time
import uuid
from typing import Any

PAYTEST_SECONDS = 3600
MAX_GRANT_CREDITS = 10000
_PAYTEST: dict[int, float] = {}


def _runtime() -> Any | None:
    for name in ("__main__", "main"):
        module = sys.modules.get(name)
        if module is not None and hasattr(module, "OWNER_ID") and hasattr(module, "DB_PATH"):
            return module
    return None


def paytest_active(user_id: int) -> bool:
    until = _PAYTEST.get(int(user_id or 0))
    if until is None:
        return False
    if until <= time.time():
        _PAYTEST.pop(int(user_id), None)
        return False
    return True


def _is_owner(mod: Any, user_id: int) -> bool:
    owner = int(getattr(mod, "OWNER_ID", 0) or 0)
    return bool(owner) and int(user_id) == owner


async def cmd_paytest(update, context) -> None:
    mod = _runtime()
    user = update.effective_user
    if mod is None or user is None or not _is_owner(mod, user.id):
        return
    arg = (context.args[0].lower() if getattr(context, "args", None) else "status")
    if arg in ("on", "1", "вкл"):
        _PAYTEST[int(user.id)] = time.time() + PAYTEST_SECONDS
        text = ("🧪 Режим «как клиент» включён на 1 час: без безлимита и без бесплатной квоты. "
                "Цены и списания — как у обычного пользователя. Выключить: /paytest off")
    elif arg in ("off", "0", "выкл"):
        _PAYTEST.pop(int(user.id), None)
        text = "🧪 Режим «как клиент» выключен, безлимит владельца снова действует."
    else:
        left = max(0, int(_PAYTEST.get(int(user.id), 0) - time.time()))
        text = (f"🧪 Режим «как клиент» включён, осталось {left // 60} мин." if paytest_active(user.id)
                else "🧪 Режим «как клиент» выключен. Включить: /paytest on")
    await update.effective_message.reply_text(text)


def grant_credits(mod: Any, user_id: int, credits: int, granted_by: int) -> float:
    """Wallet credit plus audit row, atomically. Returns the new balance in credits."""
    usd = float(mod._credits_to_usd(credits))
    now = int(time.time())
    con = sqlite3.connect(mod.DB_PATH, timeout=30)
    try:
        con.execute("BEGIN IMMEDIATE")
        con.execute("INSERT OR IGNORE INTO wallet(user_id) VALUES (?)", (int(user_id),))
        con.execute("UPDATE wallet SET usd = COALESCE(usd,0)+? WHERE user_id=?", (usd, int(user_id)))
        con.execute(
            "INSERT INTO credit_ledger(tx_id,user_id,feature,engine,provider_cost_usd,retail_usd,credits,"
            "status,metadata_json,created_ts,updated_ts) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (f"grant-{uuid.uuid4().hex}", int(user_id), "admin_grant", "owner", 0.0, usd, float(credits),
             "admin_grant", json.dumps({"granted_by": int(granted_by)}), now, now),
        )
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()
    return float(mod._usd_to_credits(mod._wallet_total_get(int(user_id))))


async def cmd_grant(update, context) -> None:
    mod = _runtime()
    user = update.effective_user
    if mod is None or user is None or not _is_owner(mod, user.id):
        return
    args = list(getattr(context, "args", None) or [])
    try:
        credits = int(args[0])
        target = int(args[1]) if len(args) > 1 else int(user.id)
    except (IndexError, ValueError):
        await update.effective_message.reply_text("Формат: /grant <кредиты> [user_id], например /grant 100")
        return
    if not 1 <= credits <= MAX_GRANT_CREDITS:
        await update.effective_message.reply_text(f"Можно начислить от 1 до {MAX_GRANT_CREDITS} кредитов за раз.")
        return
    balance = grant_credits(mod, target, credits, int(user.id))
    who = "вам" if target == int(user.id) else f"пользователю {target}"
    await update.effective_message.reply_text(
        f"✅ Начислено {credits} кр. {who}. Баланс: {int(round(balance))} кр. Запись в журнале: admin_grant."
    )
