from app.providers.base import ProviderRequest
from app.providers.comet import CometTextProvider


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
