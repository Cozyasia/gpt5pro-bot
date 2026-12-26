from app.providers.base import ProviderRequest
from app.providers.comet import CometImageProvider, CometTextProvider, CometVideoProvider, _image_result


class _FakeClient:
    available = True

    def __init__(self):
        self.calls = []

    def generate(self, *, model, prompt, messages=None, system=None):
        self.calls.append({"model": model, "prompt": prompt, "messages": messages, "system": system})
        return f"{model}:{prompt}"


def test_comet_text_provider_routes_only_allowlisted_models():
    client = _FakeClient()
    provider = CometTextProvider(client, ("claude-sonnet-5-5",), credits=3)
    request = ProviderRequest("text", {"model_id": "comet:claude-sonnet-5-5", "prompt": "hello"})

    assert provider.available is True
    assert provider.estimate_cost(request).credits == 3
    result = provider.create(request)
    assert result.output == "claude-sonnet-5-5:hello"
    assert client.calls[0]["model"] == "claude-sonnet-5-5"


def test_comet_text_provider_rejects_non_allowlisted_model():
    provider = CometTextProvider(_FakeClient(), ("claude-sonnet-5-5",))

    try:
        provider.estimate_cost(ProviderRequest("text", {"model_id": "comet:gpt-6.2-astra", "prompt": "hello"}))
    except ValueError as exc:
        assert "not enabled" in str(exc)
    else:
        raise AssertionError("non-allowlisted model must be rejected")


class _FakeImageClient:
    available = True

    def __init__(self):
        self.calls = []

    def generate(self, *, model, prompt, size="1024x1024", quality="low", output_format="png"):
        self.calls.append({"model": model, "prompt": prompt, "size": size, "quality": quality, "output_format": output_format})
        return {"image_url": "data:image/png;base64,ZmFrZQ==", "model": model}

    def edit(self, *, model, prompt, image_path, mime_type, size="1024x1024", quality="low", output_format="png"):
        self.calls.append({"operation": "edit", "model": model, "prompt": prompt, "image_path": image_path, "mime_type": mime_type})
        return {"image_url": "data:image/png;base64,ZWRpdA==", "model": model, "operation": "edit"}


def test_comet_image_provider_routes_allowlisted_models_and_returns_media():
    client = _FakeImageClient()
    provider = CometImageProvider(client, ("gpt-image-2.6-sunburst",), credits=12)
    request = ProviderRequest(
        "image",
        {"model_id": "comet:gpt-image-2.6-sunburst", "prompt": "a turquoise NEYRONIX robot"},
    )

    assert provider.available is True
    assert provider.estimate_cost(request).credits == 12
    result = provider.create(request)

    assert result.output["image_url"].startswith("data:image/png;base64,")
    assert client.calls[0]["model"] == "gpt-image-2.6-sunburst"


def test_comet_image_response_accepts_base64_and_remote_url():
    encoded = _image_result({"data": [{"b64_json": "YWJj"}]}, output_format="jpeg")
    remote = _image_result({"data": [{"url": "https://cdn.example/image.png"}]})

    assert encoded["image_url"] == "data:image/jpeg;base64,YWJj"
    assert remote["image_url"] == "https://cdn.example/image.png"


def test_comet_image_provider_routes_reference_images_to_edit_allowlist():
    client = _FakeImageClient()
    provider = CometImageProvider(
        client,
        ("gpt-image-2.6-sunburst",),
        edit_model_allowlist=("gpt-image-2.6-sunburst",),
    )

    result = provider.create(
        ProviderRequest(
            "image",
            {
                "model_id": "comet:gpt-image-2.6-sunburst",
                "prompt": "add a turquoise halo",
                "reference_path": "/tmp/reference.png",
                "mime_type": "image/png",
            },
        )
    )

    assert result.output["operation"] == "edit"
    assert client.calls[0]["operation"] == "edit"


class _FakeVideoClient:
    available = True

    def __init__(self):
        self.calls = []

    def generate(self, *, model, prompt, input_reference_path=None, mime_type="image/png", seconds=5, size="1280x720", output_path=None):
        self.calls.append({
            "model": model,
            "prompt": prompt,
            "input_reference_path": input_reference_path,
            "mime_type": mime_type,
            "seconds": seconds,
            "size": size,
            "output_path": output_path,
        })
        return {"video_url": "https://cdn.example/video.mp4", "model": model}


def test_comet_video_provider_routes_text_and_reference_video_requests():
    client = _FakeVideoClient()
    provider = CometVideoProvider(client, ("seedance-2-5",), credits=45, enabled=True)

    assert provider.available is True
    estimate = provider.estimate_cost(ProviderRequest("video", {"model_id": "comet:seedance-2-5"}))
    assert estimate.credits == 45
    result = provider.create(
        ProviderRequest(
            "video",
            {
                "model_id": "comet:seedance-2-5",
                "prompt": "slow camera push-in",
                "reference_path": "/tmp/reference.png",
                "mime_type": "image/png",
                "seconds": 5,
                "size": "720x1280",
                "output_path": "/tmp/result.mp4",
            },
        )
    )

    assert result.output["video_url"].endswith(".mp4")
    assert result.metadata["operation"] == "image-to-video"
    assert client.calls[0]["model"] == "seedance-2-5"
    assert client.calls[0]["seconds"] == 5
    assert client.calls[0]["size"] == "720x1280"
