from tests.api.test_projects_routes import client_and_token


def auth_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_medical_workspace_profile_chat_and_archive_are_persisted():
    client, token = client_and_token()
    headers = auth_headers(token)

    overview = client.get("/api/v1/medical/overview", headers=headers)
    assert overview.status_code == 200
    project_id = overview.json()["project_id"]

    profile = client.put(
        "/api/v1/medical/profile",
        headers=headers,
        json={"full_name": "Test patient", "allergies": "нет", "medications": ""},
    )
    conversation = client.post(
        "/api/v1/medical/conversations",
        headers=headers,
        json={"title": "Анализы"},
    )
    conversation_id = conversation.json()["id"]
    response = client.post(
        f"/api/v1/medical/conversations/{conversation_id}/messages",
        headers=headers,
        json={"content": "Объясни общий смысл результата", "save_to_archive": True},
    )

    assert profile.status_code == 200
    assert profile.json()["data"]["full_name"] == "Test patient"
    assert conversation.status_code == 201
    assert response.status_code == 201
    assert response.json()["assistant_message"]["role"] == "assistant"
    assert response.json()["record"]["record_type"] == "Чат"
    messages = client.get(
        f"/api/v1/medical/conversations/{conversation_id}/messages",
        headers=headers,
    )
    refreshed = client.get("/api/v1/medical/overview", headers=headers)

    assert messages.status_code == 200
    assert [item["role"] for item in messages.json()] == ["user", "assistant"]
    assert refreshed.json()["profile"]["data"]["full_name"] == "Test patient"
    assert refreshed.json()["records"][0]["record_type"] == "Чат"
    assert refreshed.json()["project_id"] == project_id


def test_medical_document_upload_is_analyzed_and_can_be_archived():
    client, token = client_and_token()
    headers = auth_headers(token)
    project_id = client.get("/api/v1/medical/overview", headers=headers).json()["project_id"]
    contents = b"Hemoglobin 130. Please explain this result."

    metadata = client.post(
        f"/api/v1/projects/{project_id}/assets",
        headers=headers,
        json={"filename": "labs.txt", "mime_type": "text/plain", "size_bytes": len(contents)},
    )
    uploaded = client.post(
        f"/api/v1/assets/{metadata.json()['id']}/upload",
        headers=headers,
        files={"file": ("labs.txt", contents, "text/plain")},
    )
    analyzed = client.post(
        "/api/v1/medical/analyze",
        headers=headers,
        json={"asset_id": metadata.json()["id"], "title": "Анализы крови"},
    )

    assert metadata.status_code == 201
    assert uploaded.status_code == 200
    assert analyzed.status_code == 201
    assert analyzed.json()["record"]["title"] == "Анализы крови"
