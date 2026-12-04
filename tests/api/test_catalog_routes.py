from tests.api.test_projects_routes import client_and_token


def test_catalog_exposes_curated_models_and_categories():
    client, token = client_and_token()
    response = client.get(
        "/api/v1/catalog/models",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 200
    body = response.json()
    model_ids = {item["id"] for item in body["items"]}
    category_ids = {item["id"] for item in body["categories"]}
    assert {"gpt-chat", "openai-images", "ai-selfie", "ai-medicine"}.issubset(model_ids)
    assert {"all", "text", "image", "video", "audio"}.issubset(category_ids)


def test_catalog_filters_models_without_removing_telegram_only_entries():
    client, token = client_and_token()
    response = client.get(
        "/api/v1/catalog/models?category=video&q=Kling",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 200
    assert [item["id"] for item in response.json()["items"]] == ["kling-video"]
    assert response.json()["items"][0]["status"] == "telegram"


def test_unknown_catalog_model_returns_not_found():
    client, token = client_and_token()
    response = client.get(
        "/api/v1/catalog/models/does-not-exist",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 404
