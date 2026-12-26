from tests.api.test_projects_routes import client_and_token
from app.providers.comet import CometTextProvider
from app.workers.tasks import run_generation_task


class _FakeCometClient:
    available = True

    def generate(self, *, model, prompt, messages=None, system=None):
        return f"{model} answered: {prompt}"


class _FakeCometCatalog:
    def get_public_model(self, model_id):
        if model_id != "comet:claude-sonnet-5-5":
            return None
        return {
            "id": model_id,
            "kind": "text",
            "source": "comet",
            "web_enabled": True,
            "provider_model": "claude-sonnet-5-5",
        }


def test_generation_estimate_must_precede_confirm_and_returns_queued_task():
    client, token = client_and_token()
    headers = {"Authorization": f"Bearer {token}"}

    estimate = client.post(
        "/api/v1/generations/estimate",
        headers=headers,
        json={"kind": "text", "payload": {"prompt": "hello"}},
    )
    confirmed = client.post(
        "/api/v1/generations/confirm",
        headers=headers,
        json={
            "kind": "text",
            "payload": {"prompt": "hello"},
            "idempotency_key": "web-1",
            "estimated_credits": 1,
            "estimate_token": estimate.json()["estimate_token"],
        },
    )

    assert estimate.status_code == 200
    assert estimate.json()["credits"] == 1
    assert estimate.json()["provider"] == "text"
    assert confirmed.status_code == 202
    assert confirmed.json()["state"] == "queued"


def test_generation_rejects_unknown_kind_without_creating_task():
    client, token = client_and_token()
    response = client.post(
        "/api/v1/generations/estimate",
        headers={"Authorization": f"Bearer {token}"},
        json={"kind": "video", "payload": {"prompt": "later"}},
    )

    assert response.status_code == 400


def test_allowlisted_comet_text_model_uses_the_web_task_pipeline():
    client, token = client_and_token()
    client.app.state.comet_catalog = _FakeCometCatalog()
    client.app.state.providers["comet_text"] = CometTextProvider(
        _FakeCometClient(), ("claude-sonnet-5-5",), credits=3
    )
    headers = {"Authorization": f"Bearer {token}"}
    payload = {"model_id": "comet:claude-sonnet-5-5", "prompt": "hello"}

    estimate = client.post("/api/v1/generations/estimate", headers=headers, json={"kind": "text", "payload": payload})
    confirmed = client.post(
        "/api/v1/generations/confirm",
        headers=headers,
        json={
            "kind": "text",
            "payload": payload,
            "idempotency_key": "comet-web-1",
            "estimated_credits": 3,
            "estimate_token": estimate.json()["estimate_token"],
        },
    )

    assert estimate.status_code == 200
    assert estimate.json()["provider"] == "comet-text"
    assert confirmed.status_code == 202
    run_generation_task(confirmed.json()["id"], client.app.state.db, client.app.state.providers)
    result = client.get(f"/api/v1/tasks/{confirmed.json()['id']}", headers=headers)

    assert result.status_code == 200
    assert result.json()["state"] == "completed"
    assert result.json()["result"] == "claude-sonnet-5-5 answered: hello"
