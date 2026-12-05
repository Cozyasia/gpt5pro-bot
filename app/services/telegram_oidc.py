from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from sqlalchemy import delete, select

from app.db import Database
from app.models import TelegramLoginNonce
from app.services.auth import InvalidTelegramAuth, TelegramIdentity


JWKS_URL = "https://oauth.telegram.org/.well-known/jwks.json"
TOKEN_URL = "https://oauth.telegram.org/token"
ISSUER = "https://oauth.telegram.org"
_NONCE_TTL_S = 300
_JWKS_TTL_S = 3600
_jwks_cache: list[dict[str, Any]] = []
_jwks_expires_at = 0.0
_jwks_lock = threading.Lock()


class TelegramLoginProviderUnavailable(RuntimeError):
    """Raised when Telegram's public signing keys cannot be reached."""


def _b64url_decode(value: str) -> bytes:
    try:
        return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
    except (ValueError, TypeError) as exc:
        raise InvalidTelegramAuth("Malformed Telegram ID token") from exc


def create_telegram_login_nonce(db: Database, ttl_s: int = _NONCE_TTL_S) -> str:
    nonce = secrets.token_urlsafe(32)
    digest = hashlib.sha256(nonce.encode()).hexdigest()
    _store_login_challenge(db, digest, ttl_s)
    return nonce


def create_telegram_login_code_challenge(
    db: Database,
    redirect_uri: str,
    ttl_s: int = _NONCE_TTL_S,
) -> tuple[str, str]:
    state = secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(32)
    _store_login_challenge(db, _oidc_code_challenge_digest(state, nonce, redirect_uri), ttl_s)
    return state, nonce


def _store_login_challenge(db: Database, digest: str, ttl_s: int) -> None:
    now = datetime.now(timezone.utc)
    with db.session() as session:
        session.execute(
            delete(TelegramLoginNonce).where(TelegramLoginNonce.expires_at <= now)
        )
        session.add(
            TelegramLoginNonce(
                digest=digest,
                expires_at=now + timedelta(seconds=ttl_s),
            )
        )


def _consume_login_challenge(db: Database, digest: str) -> None:
    now = datetime.now(timezone.utc)
    with db.session() as session:
        challenge = session.scalar(
            select(TelegramLoginNonce)
            .where(TelegramLoginNonce.digest == digest)
            .with_for_update()
        )
        if challenge is None:
            raise InvalidTelegramAuth("Login challenge is invalid or already used")
        expires_at = challenge.expires_at
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        session.delete(challenge)
        if expires_at <= now:
            raise InvalidTelegramAuth("Login challenge expired")


def consume_telegram_login_nonce(db: Database, nonce: str) -> None:
    if not nonce or len(nonce) > 256:
        raise InvalidTelegramAuth("Invalid login challenge")
    digest = hashlib.sha256(nonce.encode()).hexdigest()
    _consume_login_challenge(db, digest)


def _oidc_code_challenge_digest(state: str, nonce: str, redirect_uri: str) -> str:
    if (
        not state or len(state) > 256
        or not nonce or len(nonce) > 256
        or not redirect_uri or len(redirect_uri) > 512
    ):
        raise InvalidTelegramAuth("Invalid login challenge")
    return hashlib.sha256(f"{state}\0{nonce}\0{redirect_uri}".encode()).hexdigest()


def consume_telegram_login_code_challenge(
    db: Database,
    state: str,
    nonce: str,
    redirect_uri: str,
) -> None:
    _consume_login_challenge(db, _oidc_code_challenge_digest(state, nonce, redirect_uri))


def exchange_telegram_oidc_code(
    code: str,
    client_id: str,
    client_secret: str,
    redirect_uri: str,
    code_verifier: str,
) -> str:
    if (
        not code or len(code) > 2048
        or not client_id
        or not client_secret
        or not redirect_uri
        or not 43 <= len(code_verifier) <= 128
    ):
        raise InvalidTelegramAuth("Malformed Telegram authorization response")
    try:
        response = httpx.post(
            TOKEN_URL,
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": redirect_uri,
                "client_id": client_id,
                "code_verifier": code_verifier,
            },
            auth=(client_id, client_secret),
            timeout=10.0,
            follow_redirects=False,
        )
        if response.status_code >= 500:
            raise TelegramLoginProviderUnavailable(
                "Telegram login service is temporarily unavailable"
            )
        response.raise_for_status()
        payload = response.json()
    except TelegramLoginProviderUnavailable:
        raise
    except httpx.HTTPStatusError as exc:
        raise InvalidTelegramAuth(
            "Telegram authorization code could not be exchanged"
        ) from exc
    except (httpx.HTTPError, ValueError) as exc:
        raise TelegramLoginProviderUnavailable(
            "Telegram login service is temporarily unavailable"
        ) from exc
    id_token = payload.get("id_token") if isinstance(payload, dict) else None
    if not isinstance(id_token, str) or not id_token:
        raise InvalidTelegramAuth("Telegram did not return an ID token")
    return id_token


def _load_jwks(*, refresh: bool = False) -> list[dict[str, Any]]:
    global _jwks_cache, _jwks_expires_at
    with _jwks_lock:
        if not refresh and _jwks_cache and _jwks_expires_at > time.time():
            return _jwks_cache
        try:
            response = httpx.get(JWKS_URL, timeout=5.0, follow_redirects=False)
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise TelegramLoginProviderUnavailable(
                "Telegram login keys are temporarily unavailable"
            ) from exc
        keys = payload.get("keys") if isinstance(payload, dict) else None
        if not isinstance(keys, list) or not keys:
            raise TelegramLoginProviderUnavailable(
                "Telegram login returned an invalid key set"
            )
        _jwks_cache = [key for key in keys if isinstance(key, dict)]
        _jwks_expires_at = time.time() + _JWKS_TTL_S
        return _jwks_cache


def _signing_key(kid: str) -> dict[str, Any]:
    keys = _load_jwks()
    key = next(
        (
            item for item in keys
            if item.get("kid") == kid
            and item.get("kty") == "RSA"
            and item.get("use", "sig") == "sig"
            and item.get("alg", "RS256") == "RS256"
        ),
        None,
    )
    if key is None:
        keys = _load_jwks(refresh=True)
        key = next(
            (
                item for item in keys
                if item.get("kid") == kid
                and item.get("kty") == "RSA"
                and item.get("use", "sig") == "sig"
                and item.get("alg", "RS256") == "RS256"
            ),
            None,
        )
    if key is None:
        raise InvalidTelegramAuth("Telegram signing key was not found")
    return key


def verify_telegram_oidc_id_token(
    token: str,
    client_id: str,
    expected_nonce: str,
) -> TelegramIdentity:
    if not token or len(token) > 8192 or not client_id or not expected_nonce:
        raise InvalidTelegramAuth("Malformed Telegram login response")
    parts = token.split(".")
    if len(parts) != 3:
        raise InvalidTelegramAuth("Malformed Telegram ID token")
    try:
        header = json.loads(_b64url_decode(parts[0]))
        claims = json.loads(_b64url_decode(parts[1]))
        signature = _b64url_decode(parts[2])
    except (UnicodeDecodeError, json.JSONDecodeError, TypeError) as exc:
        raise InvalidTelegramAuth("Malformed Telegram ID token") from exc
    if not isinstance(header, dict) or not isinstance(claims, dict):
        raise InvalidTelegramAuth("Malformed Telegram ID token")
    if header.get("alg") != "RS256" or not isinstance(header.get("kid"), str):
        raise InvalidTelegramAuth("Unsupported Telegram ID token signature")
    key = _signing_key(header["kid"])
    try:
        modulus = int.from_bytes(_b64url_decode(key["n"]), "big")
        exponent = int.from_bytes(_b64url_decode(key["e"]), "big")
        public_key = rsa.RSAPublicNumbers(exponent, modulus).public_key()
        public_key.verify(
            signature,
            f"{parts[0]}.{parts[1]}".encode(),
            padding.PKCS1v15(),
            hashes.SHA256(),
        )
    except (InvalidSignature, KeyError, TypeError, ValueError) as exc:
        raise InvalidTelegramAuth("Invalid Telegram ID token signature") from exc

    now = int(time.time())
    audience = claims.get("aud")
    audience_matches = (
        audience == client_id
        or isinstance(audience, list) and client_id in audience
    )
    if not audience_matches:
        raise InvalidTelegramAuth("Telegram ID token audience does not match")
    if isinstance(audience, list) and len(audience) > 1 and claims.get("azp") != client_id:
        raise InvalidTelegramAuth("Telegram ID token authorized party does not match")
    if claims.get("iss") != ISSUER:
        raise InvalidTelegramAuth("Telegram ID token issuer does not match")
    if not isinstance(claims.get("sub"), str) or not claims["sub"]:
        raise InvalidTelegramAuth("Telegram ID token subject is missing")
    expires_at = claims.get("exp")
    issued_at = claims.get("iat")
    if (
        isinstance(expires_at, bool)
        or not isinstance(expires_at, (int, float))
        or expires_at <= now
    ):
        raise InvalidTelegramAuth("Telegram ID token expired")
    if (
        isinstance(issued_at, bool)
        or not isinstance(issued_at, (int, float))
        or issued_at > now + 60
    ):
        raise InvalidTelegramAuth("Telegram ID token issue time is invalid")
    token_nonce = claims.get("nonce")
    if not isinstance(token_nonce, str) or not hmac.compare_digest(
        token_nonce, expected_nonce
    ):
        raise InvalidTelegramAuth("Telegram ID token nonce does not match")

    telegram_id = claims.get("id")
    if isinstance(telegram_id, bool) or not str(telegram_id or "").isdigit():
        raise InvalidTelegramAuth("Telegram profile ID is missing")
    telegram_user_id = int(telegram_id)
    if telegram_user_id <= 0:
        raise InvalidTelegramAuth("Telegram profile ID is invalid")
    username = claims.get("preferred_username")
    first_name = claims.get("given_name") or claims.get("name")
    return TelegramIdentity(
        telegram_user_id=telegram_user_id,
        username=username.strip()[:160] if isinstance(username, str) and username.strip() else None,
        first_name=first_name.strip()[:160] if isinstance(first_name, str) and first_name.strip() else None,
    )
