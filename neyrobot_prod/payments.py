# -*- coding: utf-8 -*-
"""Idempotent payment processing and polling adapters for Neyro-Bot."""
from __future__ import annotations

import asyncio
import contextlib
import hashlib
import hmac
import json
import os
import time
import sqlite3
from urllib.parse import urlsplit
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import httpx

from .db import connect, init_schema, record_event


@dataclass(slots=True)
class PaymentResult:
    processed: bool
    duplicate: bool
    kind: str
    credits: int = 0
    until_ts: int = 0
    message: str = ""


def _clean_text(value: Any, limit: int = 4000) -> str:
    return str(value or "").replace("\x00", " ").strip()[:limit]


def _allowed_tier(mod: Any, tier: str) -> bool:
    tier = (tier or "").lower().strip()
    tables = [getattr(mod, "SUBS_TIERS", {}), getattr(mod, "SUBSCRIPTION_CREDITS", {})]
    return tier in {"start", "pro", "ultimate"} and any(tier in table for table in tables if isinstance(table, dict))


def _credits_to_usd(mod: Any, credits: int) -> float:
    fn = getattr(mod, "_credits_to_usd", None)
    if callable(fn):
        return float(fn(int(credits)))
    rub_per_usd = max(1.0, float(getattr(mod, "USD_RUB", 100.0) or 100.0))
    return float(credits) / rub_per_usd


def _subscription_credits(mod: Any, tier: str, months: int) -> int:
    table = getattr(mod, "SUBSCRIPTION_CREDITS", {})
    return int((table or {}).get(tier, 0) or 0) * int(months)


def _current_until_ts(con: Any, user_id: int, now_ts: int) -> int:
    row = con.execute("SELECT until_ts FROM subscriptions WHERE user_id=?", (int(user_id),)).fetchone()
    current = int(row[0] or 0) if row else 0
    return current if current > now_ts else now_ts


def _ensure_commercial_tables(con: Any) -> None:
    con.execute(
        "CREATE TABLE IF NOT EXISTS subscriptions (user_id INTEGER PRIMARY KEY, until_ts INTEGER NOT NULL, tier TEXT)"
    )
    con.execute(
        "CREATE TABLE IF NOT EXISTS wallet (user_id INTEGER PRIMARY KEY, luma_usd REAL DEFAULT 0.0, runway_usd REAL DEFAULT 0.0, img_usd REAL DEFAULT 0.0, usd REAL DEFAULT 0.0)"
    )
    cols = {str(row[1]) for row in con.execute("PRAGMA table_info(wallet)").fetchall()}
    if "usd" not in cols:
        con.execute("ALTER TABLE wallet ADD COLUMN usd REAL DEFAULT 0.0")


def _add_wallet_usd(con: Any, user_id: int, amount_usd: float) -> None:
    _ensure_commercial_tables(con)
    con.execute("INSERT OR IGNORE INTO wallet(user_id, usd) VALUES (?,0)", (int(user_id),))
    con.execute("UPDATE wallet SET usd=COALESCE(usd,0)+? WHERE user_id=?", (float(amount_usd), int(user_id)))


def process_once(
    mod: Any,
    *,
    provider: str,
    payment_id: str,
    provider_charge_id: str = "",
    user_id: int,
    kind: str,
    amount: float,
    currency: str,
    metadata: dict[str, Any],
) -> PaymentResult:
    """Apply one successful payment atomically with a unique provider/payment key."""
    db_path = str(getattr(mod, "DB_PATH", "") or "")
    if not db_path:
        raise RuntimeError("DB_PATH is not configured")
    provider = _clean_text(provider, 40).lower()
    payment_id = _clean_text(payment_id, 160)
    charge_id = _clean_text(provider_charge_id, 160)
    kind = _clean_text(kind, 40).lower()
    currency = _clean_text(currency, 12).upper()
    if not provider or not payment_id or not user_id:
        raise ValueError("provider, payment_id and user_id are required")

    init_schema(db_path)
    con = connect(db_path)
    now_ts = int(time.time())
    try:
        con.execute("BEGIN IMMEDIATE")
        if con.execute("SELECT 1 FROM marketplace_topup_outbox WHERE provider=? AND payment_id IN (?,?)",(provider,payment_id,charge_id)).fetchone():
            raise ValueError("Payment belongs to Marketplace invoice routing")
        try:
            con.execute(
                """INSERT INTO payment_events(
                       provider,payment_id,provider_charge_id,user_id,kind,amount,currency,status,
                       metadata_json,created_ts
                   ) VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (
                    provider,
                    payment_id,
                    charge_id or None,
                    int(user_id),
                    kind,
                    float(amount or 0),
                    currency,
                    "processing",
                    json.dumps(metadata, ensure_ascii=False, default=str)[:12000],
                    now_ts,
                ),
            )
        except sqlite3.IntegrityError as exc:
            text = str(exc).lower()
            if "unique" in text or "constraint" in text:
                row = con.execute(
                    "SELECT status,kind,metadata_json,user_id,amount,currency FROM payment_events WHERE provider=? AND (payment_id=? OR (provider_charge_id=? AND provider_charge_id IS NOT NULL)) ORDER BY id DESC LIMIT 1",
                    (provider, payment_id, charge_id),
                ).fetchone()
                con.rollback()
                if row is None or int(row[3]) != int(user_id) or row[1] != kind or str(row[5]).upper() != currency or abs(float(row[4]) - float(amount)) > 0.001:
                    raise ValueError("Payment identifier reused with conflicting terms")
                if json.loads(row[2] or "{}") != metadata:
                    raise ValueError("Payment identifier reused with conflicting metadata")
                return PaymentResult(False, True, row[1], message="Платёж уже обработан ранее.")
            raise

        credits = 0
        until_ts = 0
        if kind == "subscription":
            tier = str(metadata.get("tier") or "").lower().strip()
            months = int(metadata.get("months") or 1)
            if not _allowed_tier(mod, tier) or months not in {1, 3, 6, 12}:
                raise ValueError("Invalid subscription metadata")
            _ensure_commercial_tables(con)
            base_ts = _current_until_ts(con, int(user_id), now_ts)
            until_ts = base_ts + 30 * 86400 * months
            con.execute(
                """INSERT INTO subscriptions(user_id,until_ts,tier) VALUES (?,?,?)
                   ON CONFLICT(user_id) DO UPDATE SET until_ts=excluded.until_ts,tier=excluded.tier""",
                (int(user_id), int(until_ts), tier),
            )
            credits = _subscription_credits(mod, tier, months)
            if credits:
                _add_wallet_usd(con, int(user_id), _credits_to_usd(mod, credits))
        elif kind == "credit_topup":
            credits = int(metadata.get("credits") or 0)
            if credits <= 0:
                raise ValueError("Invalid credit package")
            _add_wallet_usd(con, int(user_id), _credits_to_usd(mod, credits))
        elif kind == "wallet_usd":
            usd_amount = float(metadata.get("usd_amount") or amount or 0)
            if usd_amount <= 0:
                raise ValueError("Invalid wallet amount")
            _add_wallet_usd(con, int(user_id), usd_amount)
        else:
            raise ValueError(f"Unsupported payment kind: {kind}")

        con.execute(
            "UPDATE payment_events SET status='processed',processed_ts=? WHERE provider=? AND payment_id=?",
            (now_ts, provider, payment_id),
        )
        con.commit()
        return PaymentResult(True, False, kind, credits=credits, until_ts=until_ts)
    except Exception as exc:
        with contextlib.suppress(Exception):
            con.rollback()
        record_event(
            db_path,
            "payment_processing_error",
            severity="error",
            user_id=int(user_id),
            feature=kind,
            details={"provider": provider, "payment_id": payment_id, "error": repr(exc)},
        )
        raise
    finally:
        con.close()


def _format_until(ts: int) -> str:
    return datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%Y-%m-%d") if ts else ""


async def _edit(context: Any, chat_id: int, message_id: int, text: str) -> None:
    with contextlib.suppress(Exception):
        await context.bot.edit_message_text(chat_id=chat_id, message_id=message_id, text=text)



from neyronix_pricing import credit_packages_rub as _credit_packages_rub
MARKETPLACE_TOPUP_PACKAGES_RUB = _credit_packages_rub()


def marketplace_billing_bridge_config() -> tuple[str, str]:
    bridge_url = (os.environ.get("BILLING_BRIDGE_URL") or "").strip()
    if not bridge_url:
        webapp_url = (os.environ.get("WEBAPP_URL") or "").strip()
        host = urlsplit(webapp_url).hostname or ""
        if host == "neyronix-web.onrender.com":
            bridge_url = "https://neyronix-web-api.onrender.com/api/v1/billing/internal/marketplace-topups"

    secret = (os.environ.get("BILLING_BRIDGE_SECRET") or "").strip()
    if not secret:
        bot_token = (os.environ.get("BOT_TOKEN") or os.environ.get("TELEGRAM_BOT_TOKEN") or "").strip()
        if bot_token:
            secret = hmac.new(
                bot_token.encode("utf-8"),
                b"neyronix-marketplace-topup-bridge:v1",
                hashlib.sha256,
            ).hexdigest()
    return bridge_url, secret


def secure_payments_enabled() -> bool:
    configured = os.environ.get("NEYRONIX_SECURE_PAYMENTS_ENABLED")
    if configured is not None and configured.strip():
        return configured.strip().lower() in {"1", "true", "yes", "on"}
    staging = (os.environ.get("NEYRONIX_STAGING") or "").strip().lower()
    if staging:
        return staging in {"1", "true", "yes", "on"}
    return "staging" in " ".join(
        (os.environ.get("PUBLIC_URL") or "", os.environ.get("WEBAPP_URL") or "")
    ).lower()


@contextmanager
def _marketplace_db_connection(db_path: str):
    con = connect(db_path)
    try:
        yield con
        con.commit()
    except Exception:
        with contextlib.suppress(Exception):
            con.rollback()
        raise
    finally:
        con.close()


def register_marketplace_topup(
    db_path: str,
    *,
    payment_id: str,
    user_id: int,
    chat_id: int,
    credits: int,
    amount_rub: int,
) -> None:
    """Persist an invoice before exposing its payment link to the user."""
    payment_id = _clean_text(payment_id, 160)
    user_id, chat_id = int(user_id), int(chat_id)
    credits, amount_rub = int(credits), int(amount_rub)
    if not payment_id or user_id <= 0 or chat_id == 0:
        raise ValueError("Invalid Marketplace payment identity")
    if MARKETPLACE_TOPUP_PACKAGES_RUB.get(credits) != amount_rub:
        raise ValueError("Unknown Marketplace credit package")
    init_schema(db_path)
    con = connect(db_path)
    now_ts = int(time.time())
    try:
        con.execute("BEGIN IMMEDIATE")
        row = con.execute(
            "SELECT user_id,chat_id,credits,amount_rub FROM marketplace_topup_outbox WHERE payment_id=?",
            (payment_id,),
        ).fetchone()
        if row:
            if (int(row[0]), int(row[1]), int(row[2]), int(row[3])) != (user_id, chat_id, credits, amount_rub):
                raise ValueError("Marketplace payment ID reused with conflicting terms")
        else:
            if con.execute("SELECT 1 FROM payment_events WHERE provider='yookassa' AND (payment_id=? OR provider_charge_id=?)",(payment_id,payment_id)).fetchone():
                raise ValueError("Payment already assigned to a different route")
            con.execute(
                """INSERT INTO marketplace_topup_outbox(
                       payment_id,provider,user_id,chat_id,credits,amount_rub,status,created_ts,updated_ts
                   ) VALUES (?, 'yookassa', ?, ?, ?, ?, 'awaiting_payment', ?, ?)""",
                (payment_id, user_id, chat_id, credits, amount_rub, now_ts, now_ts),
            )
            from .shared_topup import register_route
            from .web_wallet_transactions import enabled
            register_route(con,payment_id,enabled())
        con.commit()
    except Exception:
        with contextlib.suppress(Exception):
            con.rollback()
        raise
    finally:
        con.close()


def set_marketplace_topup_message(db_path: str, payment_id: str, message_id: int) -> None:
    init_schema(db_path)
    with _marketplace_db_connection(db_path) as con:
        con.execute(
            "UPDATE marketplace_topup_outbox SET message_id=?,updated_ts=? WHERE payment_id=?",
            (int(message_id), int(time.time()), _clean_text(payment_id, 160)),
        )


def _marketplace_topup_row(db_path: str, payment_id: str) -> dict[str, Any] | None:
    init_schema(db_path)
    with _marketplace_db_connection(db_path) as con:
        row = con.execute(
            """SELECT payment_id,user_id,chat_id,message_id,credits,amount_rub,status,attempts
               FROM marketplace_topup_outbox WHERE payment_id=?""",
            (_clean_text(payment_id, 160),),
        ).fetchone()
    if row is None:
        return None
    return {
        "payment_id": str(row[0]), "user_id": int(row[1]), "chat_id": int(row[2]),
        "message_id": int(row[3] or 0), "credits": int(row[4]), "amount_rub": int(row[5]),
        "status": str(row[6]), "attempts": int(row[7]),
    }


def _mark_marketplace_topup_paid(db_path: str, payment_id: str) -> None:
    now_ts = int(time.time())
    init_schema(db_path)
    with _marketplace_db_connection(db_path) as con:
        con.execute(
            """UPDATE marketplace_topup_outbox
               SET status=CASE WHEN status='delivered' THEN status ELSE 'paid_pending_delivery' END,
                   paid_ts=COALESCE(paid_ts,?),updated_ts=?
               WHERE payment_id=? AND status IN ('awaiting_payment','paid_pending_delivery','delivered')""",
            (now_ts, now_ts, _clean_text(payment_id, 160)),
        )


def _mark_marketplace_topup_failed(db_path: str, payment_id: str, reason: str) -> None:
    init_schema(db_path)
    with _marketplace_db_connection(db_path) as con:
        con.execute(
            """UPDATE marketplace_topup_outbox SET status='failed',last_error=?,updated_ts=?
               WHERE payment_id=? AND status='awaiting_payment'""",
            (_clean_text(reason, 240), int(time.time()), _clean_text(payment_id, 160)),
        )


def _touch_marketplace_topup(db_path: str, payment_id: str) -> None:
    init_schema(db_path)
    with _marketplace_db_connection(db_path) as con:
        con.execute(
            "UPDATE marketplace_topup_outbox SET updated_ts=? WHERE payment_id=? AND status!='delivered'",
            (int(time.time()), _clean_text(payment_id, 160)),
        )


async def _notify_marketplace_topup(application: Any, row: dict[str, Any], text: str) -> None:
    message_id = int(row.get("message_id") or 0)
    if message_id:
        try:
            await application.bot.edit_message_text(
                chat_id=int(row["chat_id"]), message_id=message_id, text=text,
                disable_web_page_preview=True,
            )
            return
        except Exception:
            pass
    with contextlib.suppress(Exception):
        await application.bot.send_message(
            chat_id=int(row["chat_id"]), text=text, disable_web_page_preview=True
        )


async def _deliver_marketplace_topup(mod: Any, application: Any, payment_id: str) -> tuple[bool, str]:
    db_path = str(getattr(mod, "DB_PATH", "") or "")
    row = _marketplace_topup_row(db_path, payment_id)
    if row is None:
        return False, "pending"
    if row["status"] == "delivered":
        return True, "delivered"
    if row["status"] != "paid_pending_delivery":
        return False, row["status"]
    from .shared_topup import destination, deliver
    if destination(db_path,payment_id)=="shared":
        changed=deliver(db_path,payment_id,lambda credits:_credits_to_usd(mod,credits))
        if changed:
            await _notify_marketplace_topup(application,row,
                f"✅ Оплата ЮKassa подтверждена. В единый кошелёк начислено {row['credits']} кредитов за {row['amount_rub']} ₽.")
        return True,"delivered"

    bridge_url, secret = marketplace_billing_bridge_config()
    if not bridge_url.startswith("https://") or len(secret) < 32:
        error = "Marketplace billing bridge is not configured"
        with _marketplace_db_connection(db_path) as con:
            con.execute(
                "UPDATE marketplace_topup_outbox SET attempts=attempts+1,last_error=?,updated_ts=? WHERE payment_id=?",
                (error, int(time.time()), payment_id),
            )
        return False, "configuration"

    event = {
        "telegram_user_id": row["user_id"],
        "provider": "yookassa",
        "payment_id": row["payment_id"],
        "credits": row["credits"],
        "amount_minor": row["amount_rub"] * 100,
        "currency": "RUB",
    }
    body = json.dumps(event, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    timestamp = str(int(time.time()))
    signature = hmac.new(
        secret.encode("utf-8"), timestamp.encode("ascii") + b"." + body, hashlib.sha256
    ).hexdigest()
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            response = await client.post(
                bridge_url,
                content=body,
                headers={
                    "Content-Type": "application/json",
                    "X-Neyronix-Timestamp": timestamp,
                    "X-Neyronix-Signature": signature,
                },
            )
        if response.status_code == 200:
            result = response.json()
            if result.get("ok") is True and isinstance(result.get("balance"), int):
                now_ts = int(time.time())
                with _marketplace_db_connection(db_path) as con:
                    con.execute(
                        """UPDATE marketplace_topup_outbox SET status='delivered',attempts=attempts+1,
                           last_error=NULL,delivered_ts=?,updated_ts=? WHERE payment_id=?""",
                        (now_ts, now_ts, payment_id),
                    )
                await _notify_marketplace_topup(
                    application, row,
                    f"✅ Оплата ЮKassa подтверждена. В WebApp начислено {row['credits']} кредитов за {row['amount_rub']} ₽. Доступный баланс: {result['balance']} кредитов.",
                )
                return True, "delivered"
        detail = "Telegram account is not linked to Marketplace" if response.status_code == 409 else f"bridge HTTP {response.status_code}"
        if response.status_code == 409:
            detail = "Аккаунт Telegram пока не связан с WebApp"
        if response.status_code in {401, 403}:
            detail = "Marketplace billing bridge rejected the signature"
    except Exception as exc:
        detail = f"{type(exc).__name__}: {exc}"
    with _marketplace_db_connection(db_path) as con:
        con.execute(
            """UPDATE marketplace_topup_outbox SET attempts=attempts+1,last_error=?,updated_ts=?
               WHERE payment_id=? AND status!='delivered'""",
            (_clean_text(detail, 240), int(time.time()), payment_id),
        )
    if detail == "Аккаунт Telegram пока не связан с WebApp":
        await _notify_marketplace_topup(
            application, row,
            "⚠️ Платёж подтверждён, но аккаунт Telegram ещё не связан с WebApp. Откройте WebApp и войдите в него через Telegram этим же аккаунтом. Начисление повторится автоматически; повторно платить не нужно. Если баланс не обновится, отправьте поддержке номер платежа: "
            + row["payment_id"],
        )
    else:
        await _notify_marketplace_topup(
            application, row,
            "⌛ Платёж подтверждён, начисление в WebApp задерживается. Повторно платить не нужно: система повторит начисление автоматически. Если баланс не обновится, передайте поддержке номер платежа: "
            + row["payment_id"],
        )
    return False, "pending"


async def poll_yoo_marketplace_topup(
    mod: Any, context: Any, chat_id: int, message_id: int, user_id: int,
    payment_id: str, credits: int, amount_rub: int,
) -> None:
    db_path = str(getattr(mod, "DB_PATH", "") or "")
    deadline = time.time() + max(60, int(getattr(mod, "YOO_PAYMENT_POLL_SECONDS", 900) or 900))
    try:
        while time.time() < deadline:
            payment = await mod._yoo_get_payment(payment_id)
            status = str((payment or {}).get("status") or "").lower()
            if status == "succeeded":
                amount = (payment or {}).get("amount") or {}
                try:
                    paid = float(amount.get("value") or 0)
                except (TypeError, ValueError):
                    paid = 0.0
                expected = MARKETPLACE_TOPUP_PACKAGES_RUB.get(int(credits))
                metadata = (payment or {}).get("metadata") or {}
                if (
                    str(metadata.get("kind") or "") != "marketplace_credit_topup"
                    or int(metadata.get("user_id") or 0) != int(user_id)
                    or int(metadata.get("credits") or 0) != int(credits)
                    or int(metadata.get("amount_rub") or 0) != int(amount_rub)
                    or expected != int(amount_rub)
                    or str(amount.get("currency") or "").upper() != "RUB"
                    or abs(paid - float(amount_rub)) > 0.001
                ):
                    raise ValueError("YooKassa Marketplace payment does not match the saved invoice")
                _mark_marketplace_topup_paid(db_path, payment_id)
                delivered, state = await _deliver_marketplace_topup(mod, context.application, payment_id)
                if delivered:
                    return
                if state != "pending":
                    await _edit(
                        context, chat_id, message_id,
                        "✅ Оплата подтверждена. Начисление в WebApp поставлено на повторную обработку. Повторно платить не нужно.",
                    )
                    return
                return
            if status in {"canceled", "cancelled", "failed"}:
                _mark_marketplace_topup_failed(db_path, payment_id, f"YooKassa status: {status}")
                await _edit(context, chat_id, message_id, f"❌ Оплата Marketplace не завершена. Статус: {status}.")
                return
            await asyncio.sleep(max(2.0, float(getattr(mod, "YOO_PAYMENT_POLL_INTERVAL_S", 5) or 5)))
        await _edit(
            context, chat_id, message_id,
            "⌛ Оплата пока не подтверждена. Проверьте её позже в WebApp-балансе. Если деньги списались, повторно не платите — укажите этот номер платежа поддержке: "
            + payment_id,
        )
    except Exception as exc:
        logger = getattr(mod, "log", None)
        if logger:
            logger.exception("Marketplace YooKassa top-up failed payment_id=%s: %r", payment_id, exc)
        await _edit(
            context, chat_id, message_id,
            "⚠️ Не удалось проверить пополнение Marketplace автоматически. Повторно платить не нужно. Номер платежа для поддержки: "
            + payment_id,
        )


async def marketplace_topup_recovery_tick(context: Any) -> None:
    mod = context.job.data["mod"]
    application = context.application
    db_path = str(getattr(mod, "DB_PATH", "") or "")
    init_schema(db_path)
    now_ts = int(time.time())
    with _marketplace_db_connection(db_path) as con:
        rows = con.execute(
            """SELECT payment_id,user_id,chat_id,message_id,credits,amount_rub,status,attempts
               FROM marketplace_topup_outbox
               WHERE status IN ('awaiting_payment','paid_pending_delivery') AND updated_ts<=?
               ORDER BY created_ts LIMIT 30""",
            (now_ts - 50,),
        ).fetchall()
    for raw in rows:
        row = {
            "payment_id": str(raw[0]), "user_id": int(raw[1]), "chat_id": int(raw[2]),
            "message_id": int(raw[3] or 0), "credits": int(raw[4]), "amount_rub": int(raw[5]),
            "status": str(raw[6]), "attempts": int(raw[7]),
        }
        try:
            _touch_marketplace_topup(db_path, row["payment_id"])
            if row["status"] == "awaiting_payment":
                payment = await mod._yoo_get_payment(row["payment_id"])
                status = str((payment or {}).get("status") or "").lower()
                if status in {"canceled", "cancelled", "failed"}:
                    _mark_marketplace_topup_failed(db_path, row["payment_id"], f"YooKassa status: {status}")
                    continue
                if status != "succeeded":
                    continue
                amount = (payment or {}).get("amount") or {}
                metadata = (payment or {}).get("metadata") or {}
                try:
                    paid = float(amount.get("value") or 0)
                except (TypeError, ValueError):
                    paid = 0.0
                if (
                    str(metadata.get("kind") or "") != "marketplace_credit_topup"
                    or int(metadata.get("user_id") or 0) != row["user_id"]
                    or int(metadata.get("credits") or 0) != row["credits"]
                    or int(metadata.get("amount_rub") or 0) != row["amount_rub"]
                    or MARKETPLACE_TOPUP_PACKAGES_RUB.get(row["credits"]) != row["amount_rub"]
                    or str(amount.get("currency") or "").upper() != "RUB"
                    or abs(paid - float(row["amount_rub"])) > 0.001
                ):
                    raise ValueError("YooKassa Marketplace payment does not match the saved invoice")
                _mark_marketplace_topup_paid(db_path, row["payment_id"])
            await _deliver_marketplace_topup(mod, application, row["payment_id"])
        except Exception as exc:
            logger = getattr(mod, "log", None)
            if logger:
                logger.exception("Marketplace top-up recovery failed payment_id=%s: %r", row["payment_id"], exc)


def _parse_telegram_payload(mod: Any, payload: str, rub: float) -> tuple[str, dict[str, Any]]:
    raw = (payload or "").strip()
    if raw.startswith("{"):
        with contextlib.suppress(Exception):
            obj = json.loads(raw)
            tier = str(obj.get("tier") or "").lower().strip()
            months = int(obj.get("months") or 1)
            if tier:
                return "subscription", {"tier": tier, "months": months}
    if raw.startswith("sub:"):
        _, tier, months = raw.split(":", 2)
        return "subscription", {"tier": tier.lower().strip(), "months": int(months or 1)}
    if raw.startswith("topup:"):
        _, credits_s, rub_s = raw.split(":", 2)
        resolver = getattr(mod, "_credit_pack_resolve", None)
        if not callable(resolver):
            raise ValueError("Credit package catalog unavailable")
        resolved = resolver(int(credits_s), int(rub_s))
        if not resolved:
            raise ValueError("Unknown credit package")
        credits, expected_rub = resolved
        if abs(float(expected_rub) - float(rub)) > 1.0:
            raise ValueError("Paid amount does not match package")
        return "credit_topup", {"credits": int(credits), "amount_rub": int(expected_rub)}
    raise ValueError("Unknown Telegram invoice payload")


def _subscription_amount_rub(mod: Any, tier: str, months: int) -> int:
    """Same amount the invoice was built with (PLAN_PRICE_TABLE via
    _plan_payload_and_amount), so quarter/year prices are not rejected."""
    builder = getattr(mod, "_plan_payload_and_amount", None)
    if callable(builder):
        with contextlib.suppress(Exception):
            amount = int(builder(tier, int(months))[1])
            if amount > 0:
                return amount
    plan = (getattr(mod, "SUBS_TIERS", {}) or {}).get(tier) or {}
    return int(plan.get("rub") or 0) * int(months)


def _expected_precheckout(mod: Any, payload: str) -> tuple[str, int] | None:
    raw = (payload or "").strip()
    if raw.startswith("{"):
        with contextlib.suppress(Exception):
            obj = json.loads(raw)
            tier = str(obj.get("tier") or "").lower().strip()
            months = int(obj.get("months") or 1)
            if tier and _allowed_tier(mod, tier):
                return "RUB", _subscription_amount_rub(mod, tier, months) * 100
    if raw.startswith("sub:"):
        with contextlib.suppress(Exception):
            _, tier, months_s = raw.split(":", 2)
            tier = tier.lower().strip()
            months = int(months_s or 1)
            return "RUB", _subscription_amount_rub(mod, tier, months) * 100
    if raw.startswith("topup:"):
        with contextlib.suppress(Exception):
            _, credits_s, rub_s = raw.split(":", 2)
            resolver = getattr(mod, "_credit_pack_resolve", None)
            resolved = resolver(int(credits_s), int(rub_s)) if callable(resolver) else None
            if resolved:
                _credits, rub = resolved
                return "RUB", int(rub) * 100
    return None


async def precheckout_handler(mod: Any, update: Any, context: Any) -> None:
    query = getattr(update, "pre_checkout_query", None)
    if query is None:
        return
    expected = _expected_precheckout(mod, str(getattr(query, "invoice_payload", "") or ""))
    currency = str(getattr(query, "currency", "") or "").upper()
    total = int(getattr(query, "total_amount", 0) or 0)
    if not expected:
        await query.answer(ok=False, error_message="Не удалось проверить состав счёта. Создайте новый счёт в меню бота.")
        return
    expected_currency, expected_total = expected
    if currency != expected_currency or total != expected_total:
        await query.answer(ok=False, error_message="Сумма счёта не совпадает с актуальным тарифом. Создайте новый счёт.")
        return
    await query.answer(ok=True)


async def successful_payment_handler(mod: Any, update: Any, context: Any) -> None:
    sp = getattr(getattr(update, "message", None), "successful_payment", None)
    if sp is None:
        return
    uid = int(update.effective_user.id)
    currency = str(getattr(sp, "currency", "RUB") or "RUB")
    amount_minor = int(getattr(sp, "total_amount", 0) or 0)
    amount = amount_minor / 100.0
    payload = str(getattr(sp, "invoice_payload", "") or "")
    provider_charge = str(getattr(sp, "provider_payment_charge_id", "") or "")
    telegram_charge = str(getattr(sp, "telegram_payment_charge_id", "") or "")
    payment_id = provider_charge or telegram_charge
    if not payment_id:
        raise RuntimeError("Telegram payment has no charge id")
    if currency.upper() != "RUB":
        raise ValueError("Unexpected Telegram payment currency")
    expected = _expected_precheckout(mod, payload)
    if expected is None or expected != (currency.upper(), amount_minor):
        raise ValueError("Paid Telegram invoice does not match current catalog")
    kind, metadata = _parse_telegram_payload(mod, payload, amount)
    result = process_once(
        mod,
        provider="telegram",
        payment_id=payment_id,
        provider_charge_id=telegram_charge,
        user_id=uid,
        kind=kind,
        amount=amount,
        currency=currency,
        metadata=metadata | {"invoice_payload": payload},
    )
    if result.duplicate:
        await update.effective_message.reply_text("✅ Этот платёж уже был обработан. Повторное начисление не выполнялось.")
    elif kind == "subscription":
        await update.effective_message.reply_text(
            f"🎉 Оплата прошла успешно!\n✅ Подписка {metadata['tier'].upper()} активирована до {_format_until(result.until_ts)}.\n"
            f"🪙 Кредиты начислены: {result.credits} кр."
        )
    else:
        await update.effective_message.reply_text(f"✅ Оплата подтверждена. Начислено: {result.credits} кредитов.")


async def poll_yoo_subscription(mod: Any, context: Any, chat_id: int, message_id: int, user_id: int, payment_id: str, plan_key: str, months: int) -> None:
    deadline = time.time() + max(60, int(getattr(mod, "YOO_PAYMENT_POLL_SECONDS", 900) or 900))
    while time.time() < deadline:
        payment = await mod._yoo_get_payment(payment_id)
        status = str((payment or {}).get("status") or "").lower()
        if status == "succeeded":
            amount_obj = (payment or {}).get("amount") or {}
            amount = float(amount_obj.get("value") or 0)
            plan = (getattr(mod, "SUBS_TIERS", {}) or {}).get(str(plan_key).lower().strip()) or {}
            expected = float(plan.get("rub") or 0) * int(months)
            if str(amount_obj.get("currency") or "").upper() != "RUB":
                raise RuntimeError("YooKassa subscription currency mismatch")
            if expected <= 0 or int(months) not in {1, 3, 6, 12} or abs(amount - expected) > 0.001:
                raise RuntimeError("YooKassa subscription amount mismatch")
            result = process_once(
                mod,
                provider="yookassa",
                payment_id=payment_id,
                user_id=int(user_id),
                kind="subscription",
                amount=amount,
                currency=str(amount_obj.get("currency") or "RUB"),
                metadata={"tier": plan_key, "months": int(months), "source": "direct"},
            )
            if result.duplicate:
                await _edit(context, chat_id, message_id, "✅ Платёж уже обработан ранее. Повторная активация не выполнялась.")
            else:
                await _edit(context, chat_id, message_id, f"✅ Оплата ЮKassa подтверждена.\nПодписка {plan_key.upper()} активна до {_format_until(result.until_ts)}.\n🪙 Кредиты начислены: {result.credits} кр.")
            return
        if status in {"canceled", "cancelled", "failed"}:
            await _edit(context, chat_id, message_id, f"❌ Оплата не завершена. Статус: {status}.")
            return
        await asyncio.sleep(max(2.0, float(getattr(mod, "YOO_PAYMENT_POLL_INTERVAL_S", 5) or 5)))
    await _edit(context, chat_id, message_id, "⌛ Время ожидания оплаты вышло. Создайте новый счёт или обратитесь в поддержку, если деньги списались.")


async def poll_yoo_credit(mod: Any, context: Any, chat_id: int, message_id: int, user_id: int, payment_id: str, credits: int, amount_rub: int) -> None:
    deadline = time.time() + max(60, int(getattr(mod, "YOO_PAYMENT_POLL_SECONDS", 900) or 900))
    while time.time() < deadline:
        payment = await mod._yoo_get_payment(payment_id)
        status = str((payment or {}).get("status") or "").lower()
        if status == "succeeded":
            amount_obj = (payment or {}).get("amount") or {}
            paid = float(amount_obj.get("value") or 0)
            if str(amount_obj.get("currency") or "").upper() != "RUB":
                raise RuntimeError("YooKassa currency mismatch")
            if abs(paid - float(amount_rub)) > 0.001:
                raise RuntimeError("YooKassa amount mismatch")
            result = process_once(
                mod,
                provider="yookassa",
                payment_id=payment_id,
                user_id=int(user_id),
                kind="credit_topup",
                amount=paid,
                currency=str(amount_obj.get("currency") or "RUB"),
                metadata={"credits": int(credits), "amount_rub": int(amount_rub), "source": "direct"},
            )
            text = "✅ Этот платёж уже был обработан ранее." if result.duplicate else f"✅ Оплата ЮKassa подтверждена.\nНачислено: {result.credits} кредитов за {amount_rub} ₽."
            await _edit(context, chat_id, message_id, text)
            return
        if status in {"canceled", "cancelled", "failed"}:
            await _edit(context, chat_id, message_id, f"❌ Оплата пакета кредитов не завершена. Статус: {status}.")
            return
        await asyncio.sleep(max(2.0, float(getattr(mod, "YOO_PAYMENT_POLL_INTERVAL_S", 5) or 5)))
    await _edit(context, chat_id, message_id, "⌛ Время ожидания оплаты вышло. Если деньги списались, обратитесь в поддержку.")


async def poll_crypto_wallet(mod: Any, context: Any, chat_id: int, message_id: int, user_id: int, invoice_id: str, usd_amount: float) -> None:
    for _ in range(120):
        inv = await mod._crypto_get_invoice(invoice_id)
        status = str((inv or {}).get("status") or "").lower()
        if status == "paid":
            result = process_once(
                mod,
                provider="cryptobot",
                payment_id=str(invoice_id),
                user_id=int(user_id),
                kind="wallet_usd",
                amount=float(usd_amount),
                currency=str((inv or {}).get("asset") or "USDT"),
                metadata={"usd_amount": float(usd_amount), "invoice": inv or {}},
            )
            text = "✅ Этот CryptoBot-платёж уже обработан." if result.duplicate else f"✅ CryptoBot: платёж подтверждён. Начислено: {mod._credits_fmt_from_usd(float(usd_amount))}."
            await _edit(context, chat_id, message_id, text)
            return
        if status in {"expired", "cancelled", "canceled", "failed"}:
            await _edit(context, chat_id, message_id, f"❌ CryptoBot: платёж не завершён (статус: {status}).")
            return
        await asyncio.sleep(6.0)
    await _edit(context, chat_id, message_id, "⌛ CryptoBot: время ожидания вышло. Нажмите «Проверить» позже.")


async def poll_crypto_subscription(mod: Any, context: Any, chat_id: int, message_id: int, user_id: int, invoice_id: str, tier: str, months: int) -> None:
    for _ in range(120):
        inv = await mod._crypto_get_invoice(invoice_id)
        status = str((inv or {}).get("status") or "").lower()
        if status == "paid":
            result = process_once(
                mod,
                provider="cryptobot",
                payment_id=str(invoice_id),
                user_id=int(user_id),
                kind="subscription",
                amount=float((inv or {}).get("amount") or 0),
                currency=str((inv or {}).get("asset") or "USDT"),
                metadata={"tier": tier, "months": int(months), "invoice": inv or {}},
            )
            text = "✅ Этот CryptoBot-платёж уже обработан." if result.duplicate else f"✅ CryptoBot: платёж подтверждён.\nПодписка {tier.upper()} активна до {_format_until(result.until_ts)}.\n🪙 Кредиты начислены: {result.credits} кр."
            await _edit(context, chat_id, message_id, text)
            return
        if status in {"expired", "cancelled", "canceled", "failed"}:
            await _edit(context, chat_id, message_id, f"❌ CryptoBot: оплата не завершена (статус: {status}).")
            return
        await asyncio.sleep(6.0)
    await _edit(context, chat_id, message_id, "⌛ CryptoBot: время ожидания вышло. Нажмите «Проверить» позже.")


def patch_runtime(mod: Any) -> bool:
    required = ("DB_PATH", "_yoo_get_payment", "_crypto_get_invoice")
    if not all(hasattr(mod, name) for name in required):
        return False

    async def yoo_sub(context: Any, chat_id: int, message_id: int, user_id: int, payment_id: str, plan_key: str, months: int):
        return await poll_yoo_subscription(mod, context, chat_id, message_id, user_id, payment_id, plan_key, months)

    async def yoo_credit(context: Any, chat_id: int, message_id: int, user_id: int, payment_id: str, credits: int, amount_rub: int):
        return await poll_yoo_credit(mod, context, chat_id, message_id, user_id, payment_id, credits, amount_rub)

    async def yoo_marketplace(context: Any, chat_id: int, message_id: int, user_id: int, payment_id: str, credits: int, amount_rub: int):
        return await poll_yoo_marketplace_topup(mod, context, chat_id, message_id, user_id, payment_id, credits, amount_rub)

    async def crypto_wallet(context: Any, chat_id: int, message_id: int, user_id: int, invoice_id: str, usd_amount: float):
        return await poll_crypto_wallet(mod, context, chat_id, message_id, user_id, invoice_id, usd_amount)

    async def crypto_sub(context: Any, chat_id: int, message_id: int, user_id: int, invoice_id: str, tier: str, months: int):
        return await poll_crypto_subscription(mod, context, chat_id, message_id, user_id, invoice_id, tier, months)

    async def successful(update: Any, context: Any):
        try:
            await successful_payment_handler(mod, update, context)
        except Exception as exc:
            logger = getattr(mod, "log", None)
            if logger:
                logger.exception("production successful_payment failed: %r", exc)
            with contextlib.suppress(Exception):
                await update.effective_message.reply_text("⚠️ Платёж получен, но автоматическая обработка не завершилась. Повторно платить не нужно; обратитесь в поддержку.")

    yoo_sub._prod_v119_payment = True  # type: ignore[attr-defined]
    yoo_credit._prod_v119_payment = True  # type: ignore[attr-defined]
    yoo_marketplace._prod_v119_payment = True  # type: ignore[attr-defined]
    crypto_wallet._prod_v119_payment = True  # type: ignore[attr-defined]
    crypto_sub._prod_v119_payment = True  # type: ignore[attr-defined]
    successful._prod_v119_payment = True  # type: ignore[attr-defined]
    mod._poll_yoo_subscription_payment = yoo_sub
    mod._poll_yoo_credit_payment = yoo_credit
    mod._poll_yoo_marketplace_topup = yoo_marketplace
    mod._poll_crypto_invoice = crypto_wallet
    mod._poll_crypto_sub_invoice = crypto_sub
    mod.on_successful_payment = successful
    mod._PROD_PAYMENTS_PATCHED = True
    return True


__all__ = [
    "PaymentResult",
    "process_once",
    "successful_payment_handler",
    "precheckout_handler",
    "register_marketplace_topup",
    "set_marketplace_topup_message",
    "marketplace_topup_recovery_tick",
    "poll_yoo_marketplace_topup",
    "patch_runtime",
]
