from typing import Protocol

from app.providers.base import CostEstimate, ProviderCapabilities, ProviderRequest, ProviderResult


class ImageClient(Protocol):
    def generate(self, prompt: str) -> dict: ...


class ImageProvider:
    def __init__(self, client: ImageClient, provider_name: str = "images"):
        self.client = client
        self.provider_name = provider_name

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(frozenset({"image"}), self.provider_name)

    @property
    def available(self) -> bool:
        return getattr(self.client, "available", True)

    def estimate_cost(self, request: ProviderRequest) -> CostEstimate:
        return CostEstimate(credits=10, provider_name=self.provider_name)

    def create(self, request: ProviderRequest) -> ProviderResult:
        prompt = str(request.payload.get("prompt", "")).strip()
        if not prompt:
            raise ValueError("Image prompt is required")
        return ProviderResult(self.client.generate(prompt), {"kind": "image"})
