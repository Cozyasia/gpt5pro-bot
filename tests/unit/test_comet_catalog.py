import httpx

from app.services.comet_catalog import CometCatalog


class _Response:
    def raise_for_status(self):
        return None

    def json(self):
        return {
            "total": 2,
            "data": [
                {
                    "id": "kling-4.0",
                    "name": "Kling Video 4.0",
                    "provider": "Kling",
                    "model_type": "video",
                    "features": ["text-to-video", "image-to-video"],
                    "pricing": {"currency": "USD", "input": 1, "secret": "never expose"},
                },
                {
                    "id": "hidden-model",
                    "name": "Hidden",
                    "provider": "Comet",
                    "model_type": "text",
                    "hidden": True,
                },
            ],
        }


class _FailureResponse:
    def raise_for_status(self):
        raise httpx.RequestError("temporary outage", request=httpx.Request("GET", "https://example.com"))


def test_comet_catalog_normalizes_public_models(monkeypatch):
    monkeypatch.setattr("app.services.comet_catalog.httpx.get", lambda *args, **kwargs: _Response())
    catalog = CometCatalog(enabled=True, ttl_s=900)

    models = catalog.list_public_models()

    assert [model["id"] for model in models] == ["comet:kling-4.0"]
    assert models[0]["status"] == "catalog"
    assert models[0]["room_status"] == "catalog"
    assert models[0]["provider_model"] == "kling-4.0"
    assert models[0]["comet_features"] == ["text-to-video", "image-to-video"]
    assert models[0]["pricing"] == {"currency": "USD", "input": 1}
    assert catalog.metadata()["items"] == 1


def test_comet_catalog_uses_cache_when_refresh_fails(monkeypatch):
    responses = iter([_Response(), _FailureResponse()])
    monkeypatch.setattr(
        "app.services.comet_catalog.httpx.get",
        lambda *args, **kwargs: next(responses),
    )
    def _urlopen_failure(*args, **kwargs):
        raise OSError("temporary outage")

    monkeypatch.setattr("app.services.comet_catalog.urllib.request.urlopen", _urlopen_failure)
    catalog = CometCatalog(enabled=True, ttl_s=0)

    first = catalog.list_public_models()
    second = catalog.list_public_models()

    assert first == second
    catalog.ttl_s = 900
    assert catalog.metadata()["error"] == "temporary outage"


def test_allowlisted_openai_text_model_is_published_as_a_ready_web_room(monkeypatch):
    monkeypatch.setattr("app.services.comet_catalog.httpx.get", lambda *args, **kwargs: _Response())
    catalog = CometCatalog(
        enabled=True,
        web_text_models=("kling-4.0",),
        api_key_configured=True,
        web_text_credits=3,
    )

    models = catalog.list_public_models()

    # Kling is a video record and must not be accidentally exposed by the text
    # room allowlist, even when an operator makes a configuration mistake.
    assert models[0]["status"] == "catalog"
    assert models[0]["web_enabled"] is False


def test_allowlisted_text_model_uses_openai_chat_endpoint(monkeypatch):
    class _TextResponse(_Response):
        def json(self):
            return {
                "total": 1,
                "data": [
                    {
                        "id": "claude-sonnet-5-5",
                        "name": "Claude Sonnet 5.5",
                        "provider": "Anthropic",
                        "model_type": "text",
                        "features": ["text-to-text"],
                        "endpoints": {"openai-chat": {"path": "/v1/chat/completions"}},
                    }
                ],
            }

    monkeypatch.setattr("app.services.comet_catalog.httpx.get", lambda *args, **kwargs: _TextResponse())
    catalog = CometCatalog(
        enabled=True,
        web_text_models=("claude-sonnet-5-5",),
        api_key_configured=True,
        web_text_credits=3,
    )

    model = catalog.list_public_models()[0]

    assert model["status"] == "ready"
    assert model["web_enabled"] is True
    assert model["room_status"] == "ready"
    assert model["delivery"] == "web"
    assert model["credits"] == 3


def test_allowlisted_image_model_uses_shared_generations_endpoint(monkeypatch):
    class _ImageResponse(_Response):
        def json(self):
            return {
                "total": 1,
                "data": [
                    {
                        "id": "gpt-image-2.6-sunburst",
                        "name": "GPT Image 2.6",
                        "provider": "OpenAI",
                        "model_type": "image",
                        "features": ["image-editing", "text-to-image"],
                        "endpoints": {"openai-image": {"path": "/v1/images/generations"}},
                    }
                ],
            }

    monkeypatch.setattr("app.services.comet_catalog.httpx.get", lambda *args, **kwargs: _ImageResponse())
    catalog = CometCatalog(
        enabled=True,
        web_image_models=("gpt-image-2.6-sunburst",),
        web_image_edit_models=("gpt-image-2.6-sunburst",),
        api_key_configured=True,
        web_image_credits=12,
    )

    model = catalog.list_public_models()[0]

    assert model["status"] == "ready"
    assert model["web_enabled"] is True
    assert model["kind"] == "image"
    assert model["credits"] == 12
    assert model["comet_endpoint_paths"] == ["/v1/images/generations"]
    assert model["image_edit_enabled"] is False


def test_image_model_edit_capability_requires_the_multipart_edit_endpoint(monkeypatch):
    class _ImageEditResponse(_Response):
        def json(self):
            return {
                "total": 1,
                "data": [
                    {
                        "id": "gpt-image-2.6-sunburst",
                        "name": "GPT Image 2.6",
                        "provider": "OpenAI",
                        "model_type": "image",
                        "features": ["image-editing", "text-to-image"],
                        "endpoints": {
                            "openai-image": {"path": "/v1/images/generations"},
                            "openai-image-edit": {"path": "/v1/images/edits"},
                        },
                    }
                ],
            }

    monkeypatch.setattr("app.services.comet_catalog.httpx.get", lambda *args, **kwargs: _ImageEditResponse())
    catalog = CometCatalog(
        enabled=True,
        web_image_models=("gpt-image-2.6-sunburst",),
        web_image_edit_models=("gpt-image-2.6-sunburst",),
        api_key_configured=True,
    )

    model = catalog.list_public_models()[0]

    assert model["status"] == "ready"
    assert model["image_edit_enabled"] is True


def test_allowlisted_seedance_video_room_requires_create_and_status_routes(monkeypatch):
    class _VideoResponse(_Response):
        def json(self):
            return {
                "total": 1,
                "data": [
                    {
                        "id": "seedance-2-5",
                        "name": "Seedance 2.5",
                        "provider": "Bytedance",
                        "model_type": "video",
                        "features": ["text-to-video", "image-to-video"],
                        "endpoints": "{\"openai-video\": {\"path\": \"/v1/videos\"}, \"openai-video-result\": {\"path\": \"/v1/videos/{id}\"}}",
                    }
                ],
            }

    monkeypatch.setattr("app.services.comet_catalog.httpx.get", lambda *args, **kwargs: _VideoResponse())
    catalog = CometCatalog(
        enabled=True,
        web_video_models=("seedance-2-5",),
        api_key_configured=True,
        web_video_credits=45,
    )

    model = catalog.list_public_models()[0]

    assert model["status"] == "ready"
    assert model["web_enabled"] is True
    assert model["credits"] == 45
    assert model["video_image_to_video_enabled"] is True
