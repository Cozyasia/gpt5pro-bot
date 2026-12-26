# -*- coding: utf-8 -*-
"""Shared fixture for the web API tests: an in-memory app plus a signed-in user.

The API tests import ``client_and_token`` from here. Text and vision providers
are replaced with local fakes, so no test reaches a paid provider or needs a key.
"""
from __future__ import annotations

from fastapi.testclient import TestClient

from app.api.main import create_app
from app.db import Database
from app.providers.text import TextProvider
from app.providers.vision import VisionProvider
from app.services.auth import TelegramIdentity, issue_access_token, upsert_telegram_user

BOT_TOKEN = "123456:TEST-BOT-TOKEN"
SESSION_SECRET = "test-session-secret-0123456789-abcdef"


class FakeTextClient:
    available = True

    def generate(self, prompt: str) -> str:
        return "Тестовый ответ: " + str(prompt)[:80]


class FakeVisionClient:
    available = True

    def generate(self, prompt: str, image_b64: str, mime_type: str) -> str:
        return "Тестовый разбор изображения"


def client_and_token(telegram_user_id: int = 424242):
    db = Database("sqlite:///:memory:")
    db.create_all()
    app = create_app(db, bot_token=BOT_TOKEN, session_secret=SESSION_SECRET)
    app.state.providers["text"] = TextProvider(FakeTextClient())
    app.state.providers["medical_image"] = VisionProvider(FakeVisionClient())
    user = upsert_telegram_user(
        db, TelegramIdentity(telegram_user_id=telegram_user_id, username="tester", first_name="Test")
    )
    token, _expires = issue_access_token(user.id, SESSION_SECRET)
    return TestClient(app), token


def test_private_routes_require_a_session_token():
    client, token = client_and_token()
    assert client.get("/api/v1/medical/overview").status_code in (401, 403)
    authorized = client.get("/api/v1/medical/overview", headers={"Authorization": f"Bearer {token}"})
    assert authorized.status_code == 200
