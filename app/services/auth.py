import base64
import hashlib
import hmac
import json
import secrets
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qsl

from sqlalchemy import select, text

from app.db import Database
from app.models import AccountIdentity, CreditLedgerEntry, TelegramAuthAssertion, User


class InvalidTelegramAuth(ValueError):
    """Raised when Telegram WebApp init data cannot be trusted."""


@dataclass(frozen=True)
class TelegramIdentity:
    telegram_user_id: int
    username: str | None
    first_name: str | None


def verify_telegram_init_data(
    init_data: str,
    bot_token: str,
    max_age_s: int = 86_400,
) -> TelegramIdentity:
    pairs = dict(parse_qsl(init_data, keep_blank_values=True))
    received_hash = pairs.pop("hash", "")
    if not received_hash:
        raise InvalidTelegramAuth("Missing signature")
    canonical = "\n".join(f"{key}={pairs[key]}" for key in sorted(pairs))
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    expected_hash = hmac.new(secret, canonical.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(received_hash, expected_hash):
        raise InvalidTelegramAuth("Invalid signature")

    try:
        auth_date = int(pairs["auth_date"])
        user = json.loads(pairs["user"])
        user_id = int(user["id"])
    except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        raise InvalidTelegramAuth("Malformed identity payload") from exc
    now = int(time.time())
    if now - auth_date > max_age_s:
        raise InvalidTelegramAuth("Telegram auth data expired")
    if auth_date > now + 60:
        raise InvalidTelegramAuth("Telegram auth data is from the future")
    return TelegramIdentity(
        telegram_user_id=user_id,
        username=user.get("username"),
        first_name=user.get("first_name"),
    )


def upsert_telegram_user(db: Database, identity: TelegramIdentity) -> User:
    if type(identity.telegram_user_id) is not int or not 0<identity.telegram_user_id<2**63:
        raise InvalidTelegramAuth("Invalid Telegram identity")
    with db.session() as session:
        if db.engine.dialect.name == "sqlite":
            session.execute(text("BEGIN IMMEDIATE"))
        account_identity = session.scalar(
            select(AccountIdentity).where(
                AccountIdentity.provider == "telegram",
                AccountIdentity.subject == str(identity.telegram_user_id),
            )
        )
        if account_identity is not None:
            account_identity.username = identity.username
            return session.get(User, account_identity.user_id)
        user = User()
        session.add(user)
        session.flush()
        session.add(
            AccountIdentity(
                user_id=user.id,
                provider="telegram",
                subject=str(identity.telegram_user_id),
                username=identity.username,
            )
        )
        grant=CreditLedgerEntry(user_id=user.id,kind="welcome",amount=100,reference_key=f"welcome:{user.id}")
        session.add(grant)
        from app.services.shared_wallet import paid_enabled
        if paid_enabled():
            session.flush()
            from app.services.shared_welcome import stage_new_grant
            stage_new_grant(session,user.id,identity.telegram_user_id,grant)
        return user


def issue_access_token(user_id: int, secret: str, ttl_s: int = 86_400) -> tuple[str, int]:
    expires_at = int(time.time()) + ttl_s
    payload = base64.urlsafe_b64encode(
        json.dumps(
            {"sub": user_id, "exp": expires_at, "jti": secrets.token_urlsafe(12)},
            separators=(",", ":"),
        ).encode()
    ).decode().rstrip("=")
    signature = hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()
    return f"{payload}.{signature}", expires_at


def consume_telegram_assertion(db: Database, init_data: str, ttl_s: int = 600) -> None:
    digest = hashlib.sha256(init_data.encode()).hexdigest()
    now = datetime.now(timezone.utc)
    with db.session() as session:
        existing = session.get(TelegramAuthAssertion, digest)
        if existing is not None:
            expires_at = existing.expires_at
            if expires_at.tzinfo is None:
                expires_at = expires_at.replace(tzinfo=timezone.utc)
            if expires_at > now:
                raise InvalidTelegramAuth("Telegram auth data has already been used")
        session.merge(
            TelegramAuthAssertion(
                digest=digest,
                expires_at=now + timedelta(seconds=ttl_s),
            )
        )


def decode_access_token(token: str, secret: str) -> int:
    try:
        payload, signature = token.split(".", 1)
        expected = hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected):
            raise InvalidTelegramAuth("Invalid access token")
        padded = payload + "=" * (-len(payload) % 4)
        data = json.loads(base64.urlsafe_b64decode(padded.encode()))
        if int(data["exp"]) < int(time.time()):
            raise InvalidTelegramAuth("Access token expired")
        return int(data["sub"])
    except (ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
        raise InvalidTelegramAuth("Malformed access token") from exc
