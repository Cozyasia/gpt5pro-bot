import hashlib
import hmac
import json
import time

from fastapi.testclient import TestClient

from app.api.main import create_app
from app.db import Database
from app.models import AccountIdentity, CreditLedgerEntry, User
from app.services.auth import issue_access_token


TOKEN_SECRET = "test-session-secret-that-is-at-least-32-chars"
BRIDGE_SECRET = "test-billing-bridge-secret-at-least-32-characters"


def _client(monkeypatch):
    monkeypatch.setenv("BILLING_BRIDGE_SECRET", BRIDGE_SECRET)
    db = Database("sqlite:///:memory:")
    db.create_all()
    app = create_app(db, bot_token="123:test-token", session_secret=TOKEN_SECRET)
    with db.session() as session:
        user = User()
        session.add(user)
        session.flush()
        user_id = user.id
        session.add(AccountIdentity(
            user_id=user_id,
            provider="telegram",
            subject="7654321",
            username="marketplace_test",
        ))
        session.add(CreditLedgerEntry(
            user_id=user_id,
            kind="welcome",
            amount=100,
            reference_key=f"welcome:{user_id}",
        ))
    token, _ = issue_access_token(user_id, TOKEN_SECRET)
    return TestClient(app), token


def _signed_headers(event):
    body = json.dumps(event, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    timestamp = str(int(time.time()))
    signature = hmac.new(
        BRIDGE_SECRET.encode(),
        timestamp.encode("ascii") + b"." + body,
        hashlib.sha256,
    ).hexdigest()
    return body, {
        "Content-Type": "application/json",
        "X-Neyronix-Timestamp": timestamp,
        "X-Neyronix-Signature": signature,
    }


def _event(**overrides):
    event = {
        "telegram_user_id": 7654321,
        "provider": "yookassa",
        "payment_id": "yoo-marketplace-payment-001",
        "credits": 1000,
        "amount_minor": 99000,
        "currency": "RUB",
    }
    event.update(overrides)
    return event


def test_pricing_exposes_only_fixed_marketplace_packages(monkeypatch):
    client, _ = _client(monkeypatch)
    response = client.get("/api/v1/billing/pricing")

    assert response.status_code == 200
    pricing = response.json()
    assert pricing["marketplace_topups_enabled"] is True
    assert pricing["bot_username"] == "neyronixbot"
    assert pricing["topup_packages"] == [
        {"credits": 1000, "amount_rub": 990, "start_parameter": "pay_marketplace_1000"},
        {"credits": 3000, "amount_rub": 2790, "start_parameter": "pay_marketplace_3000"},
        {"credits": 7000, "amount_rub": 6290, "start_parameter": "pay_marketplace_7000"},
    ]


def test_signed_marketplace_payment_is_credited_once(monkeypatch):
    client, token = _client(monkeypatch)
    event = _event()
    body, headers = _signed_headers(event)
    first = client.post("/api/v1/billing/internal/marketplace-topups", content=body, headers=headers)
    second = client.post("/api/v1/billing/internal/marketplace-topups", content=body, headers=headers)

    assert first.status_code == 200
    assert first.json()["duplicate"] is False
    assert first.json()["balance"] == 1100
    assert second.status_code == 200
    assert second.json()["duplicate"] is True
    assert client.get(
        "/api/v1/billing/balance",
        headers={"Authorization": f"Bearer {token}"},
    ).json()["credits"] == 1100


def test_marketplace_bridge_rejects_bad_signatures_unlinked_users_and_wrong_amounts(monkeypatch):
    client, _ = _client(monkeypatch)
    body, headers = _signed_headers(_event())
    headers["X-Neyronix-Signature"] = "0" * 64
    bad_signature = client.post(
        "/api/v1/billing/internal/marketplace-topups",
        content=body,
        headers=headers,
    )

    unlinked_body, unlinked_headers = _signed_headers(_event(telegram_user_id=9999999))
    unlinked = client.post(
        "/api/v1/billing/internal/marketplace-topups",
        content=unlinked_body,
        headers=unlinked_headers,
    )
    wrong_body, wrong_headers = _signed_headers(_event(payment_id="wrong-amount", amount_minor=99001))
    wrong_amount = client.post(
        "/api/v1/billing/internal/marketplace-topups",
        content=wrong_body,
        headers=wrong_headers,
    )

    assert bad_signature.status_code == 401
    assert unlinked.status_code == 409
    assert wrong_amount.status_code == 422
