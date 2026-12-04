from tests.api.test_projects_routes import client_and_token


def test_catalog_exposes_models_without_mixing_telegram_workflows():
    client, token = client_and_token()
    response = client.get(
        "/api/v1/catalog/models",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 200
    body = response.json()
    model_ids = {item["id"] for item in body["items"]}
    category_ids = {item["id"] for item in body["categories"]}
    assert {"gpt-chat", "openai-images"}.issubset(model_ids)
    assert {"runway-image-video", "kling-video", "sora-2-video", "speech-studio"}.issubset(model_ids)
    assert not {"ai-selfie", "ai-medicine", "midjourney-workflow"}.intersection(model_ids)
    assert {"all", "text", "image", "video", "audio"}.issubset(category_ids)
    gpt = next(item for item in body["items"] if item["id"] == "gpt-chat")
    assert gpt["capabilities"]
    assert gpt["delivery"] in {"web", "web_and_telegram"}
    assert body["meta"]["comet"]["enabled"] is False


def test_catalog_filters_only_real_model_entries():
    client, token = client_and_token()
    response = client.get(
        "/api/v1/catalog/models?category=text&q=GPT",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 200
    assert [item["id"] for item in response.json()["items"]] == ["gpt-chat"]
    assert response.json()["items"][0]["status"] == "ready"


def test_existing_telegram_models_are_models_while_workflows_stay_scenarios():
    client, token = client_and_token()
    response = client.get(
        "/api/v1/catalog/models?category=video&q=Kling",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 200
    item_ids = {item["id"] for item in response.json()["items"]}
    assert "kling-video" in item_ids
    assert all(item_id.startswith("comet:") or item_id == "kling-video" for item_id in item_ids)
    kling = next(item for item in response.json()["items"] if item["id"] == "kling-video")
    assert kling["status"] == "telegram"


def test_unknown_catalog_model_returns_not_found():
    client, token = client_and_token()
    response = client.get(
        "/api/v1/catalog/models/does-not-exist",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 404


def test_telegram_scenarios_are_exposed_as_a_separate_catalog():
    client, token = client_and_token()
    response = client.get(
        "/api/v1/catalog/scenarios?category=video",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["items"]
    assert all(item["channel"] == "telegram" for item in body["items"])
    assert any(item["id"] == "telegram-photo-animation" for item in body["items"])
    assert any(item["id"] == "telegram-selfie-star" for item in client.get(
        "/api/v1/catalog/scenarios",
        headers={"Authorization": f"Bearer {token}"},
    ).json()["items"])
    assert any(item["name"] == "AI-Медицина" for item in client.get(
        "/api/v1/catalog/scenarios",
        headers={"Authorization": f"Bearer {token}"},
    ).json()["items"])
    assert body["items"][0]["launch_url"].startswith("https://t.me/")


def test_unknown_telegram_scenario_returns_not_found():
    client, token = client_and_token()
    response = client.get(
        "/api/v1/catalog/scenarios/does-not-exist",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 404
