import base64
import json
import time

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from app.db import Database
from app.services.auth import InvalidTelegramAuth, TelegramIdentity, upsert_telegram_user
from app.services.telegram_oidc import (
    consume_telegram_login_nonce,
    create_telegram_login_nonce,
    verify_telegram_oidc_id_token,
)


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _token(private_key, claims: dict, kid: str = "telegram-test-key") -> str:
    header = _b64url(json.dumps({"alg": "RS256", "kid": kid}, separators=(",", ":")).encode())
    payload = _b64url(json.dumps(claims, separators=(",", ":")).encode())
    signing_input = f"{header}.{payload}".encode()
    signature = private_key.sign(signing_input, padding.PKCS1v15(), hashes.SHA256())
    return f"{header}.{payload}.{_b64url(signature)}"


def _jwks(private_key) -> list[dict[str, str]]:
    numbers = private_key.public_key().public_numbers()
    return [{
        "kid": "telegram-test-key",
        "kty": "RSA",
        "use": "sig",
        "alg": "RS256",
        "n": _b64url(numbers.n.to_bytes((numbers.n.bit_length() + 7) // 8, "big")),
        "e": _b64url(numbers.e.to_bytes((numbers.e.bit_length() + 7) // 8, "big")),
    }]


@pytest.fixture
def database():
    db = Database("sqlite:///:memory:")
    db.create_all()
    yield db
    db.dispose()


def test_oidc_login_verifies_telegram_and_resolves_same_account(monkeypatch, database):
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    monkeypatch.setattr("app.services.telegram_oidc._load_jwks", lambda refresh=False: _jwks(private_key))
    now = int(time.time())
    nonce = create_telegram_login_nonce(database)
    claims = {
        "iss": "https://oauth.telegram.org",
        "aud": "telegram-client-123",
        "sub": "stable-telegram-subject",
        "id": 424242,
        "iat": now,
        "exp": now + 3600,
        "nonce": nonce,
        "preferred_username": "neyronix_user",
        "given_name": "Neyronix",
    }

    identity = verify_telegram_oidc_id_token(
        _token(private_key, claims),
        "telegram-client-123",
        nonce,
    )
    consume_telegram_login_nonce(database, nonce)
    website_user = upsert_telegram_user(database, identity)
    mini_app_user = upsert_telegram_user(
        database,
        TelegramIdentity(telegram_user_id=424242, username=None, first_name="Neyronix"),
    )

    assert identity.telegram_user_id == 424242
    assert identity.username == "neyronix_user"
    assert website_user.id == mini_app_user.id


def test_oidc_login_rejects_wrong_audience(monkeypatch):
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    monkeypatch.setattr("app.services.telegram_oidc._load_jwks", lambda refresh=False: _jwks(private_key))
    now = int(time.time())
    claims = {
        "iss": "https://oauth.telegram.org",
        "aud": "some-other-client",
        "sub": "stable-telegram-subject",
        "id": 424242,
        "iat": now,
        "exp": now + 3600,
        "nonce": "single-use-nonce",
    }

    with pytest.raises(InvalidTelegramAuth, match="audience"):
        verify_telegram_oidc_id_token(
            _token(private_key, claims),
            "telegram-client-123",
            "single-use-nonce",
        )


def test_oidc_login_rejects_nonce_mismatch(monkeypatch):
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    monkeypatch.setattr("app.services.telegram_oidc._load_jwks", lambda refresh=False: _jwks(private_key))
    now = int(time.time())
    claims = {
        "iss": "https://oauth.telegram.org",
        "aud": "telegram-client-123",
        "sub": "stable-telegram-subject",
        "id": 424242,
        "iat": now,
        "exp": now + 3600,
        "nonce": "other-nonce",
    }

    with pytest.raises(InvalidTelegramAuth, match="nonce"):
        verify_telegram_oidc_id_token(
            _token(private_key, claims),
            "telegram-client-123",
            "single-use-nonce",
        )


def test_login_challenge_can_only_be_used_once(database):
    nonce = create_telegram_login_nonce(database)
    consume_telegram_login_nonce(database, nonce)

    with pytest.raises(InvalidTelegramAuth, match="already used"):
        consume_telegram_login_nonce(database, nonce)
