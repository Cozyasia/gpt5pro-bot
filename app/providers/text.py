from typing import Protocol

from app.providers.base import CostEstimate, ProviderCapabilities, ProviderRequest, ProviderResult


class TextClient(Protocol):
    def generate(self, prompt: str) -> str: ...


class TextProvider:
    def __init__(self, client: TextClient, provider_name: str = "text"):
        self.client = client
        self.provider_name = provider_name

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(frozenset({"text"}), self.provider_name)

    @property
    def available(self) -> bool:
        return getattr(self.client, "available", True)

    def estimate_cost(self, request: ProviderRequest) -> CostEstimate:
        return CostEstimate(credits=1, provider_name=self.provider_name)

    def create(self, request: ProviderRequest) -> ProviderResult:
        prompt = str(request.payload.get("prompt", "")).strip()
        if not prompt:
            raise ValueError("Text prompt is required")
        return ProviderResult(self.client.generate(prompt), {"kind": "text"})
