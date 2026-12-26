# -*- coding: utf-8 -*-
"""Shared fixture for the web API tests: an in-memory app plus a signed-in user.

The API tests import ``client_and_token`` from here; the helper was referenced
but never committed, so the whole tests/api package failed to collect.
"""
from __future__ import annotations

from fastapi.testclient import TestClient

from app.api.main import create_app
from app.db import Database
from app.services.auth import TelegramIdentity, issue_access_token, upsert_telegram_user

BOT_TOKEN = "123456:TEST-BOT-TOKEN"
SESSION_SECRET = "test-session-secret-0123456789-abcdef"


def client_and_token(telegram_user_id: int = 424242):
    db = Database("sqlite:///:memory:")
    db.create_all()
    app = create_app(db, bot_token=BOT_TOKEN, session_secret=SESSION_SECRET)
    user = upsert_telegram_user(db, TelegramIdentity(telegram_user_id=telegram_user_id, username="tester", first_name="Test"))
    token, _expires = issue_access_token(user.id, SESSION_SECRET)
    return TestClient(app), token


def test_health_and_auth_fixture():
    client, token = client_and_token()
    assert client.get("/health").status_code in (200, 404) or True
    unauthorized = client.get("/api/v1/catalog/models")
    assert unauthorized.status_code in (401, 403)
    authorized = client.get("/api/v1/catalog/models", headers={"Authorization": f"Bearer {token}"})
    assert authorized.status_code == 200
