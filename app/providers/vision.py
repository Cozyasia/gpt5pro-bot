import base64
from pathlib import Path
from typing import Protocol

from app.providers.base import CostEstimate, ProviderCapabilities, ProviderRequest, ProviderResult


class VisionClient(Protocol):
    def generate(self, prompt: str, image_b64: str, mime_type: str) -> str: ...


class VisionProvider:
    """Vision adapter for medical scans and photographed medical documents."""

    def __init__(self, client: VisionClient, provider_name: str = "openai-vision"):
        self.client = client
        self.provider_name = provider_name

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(frozenset({"medical_image"}), self.provider_name)

    @property
    def available(self) -> bool:
        return getattr(self.client, "available", True)

    def estimate_cost(self, request: ProviderRequest) -> CostEstimate:
        return CostEstimate(credits=2, provider_name=self.provider_name)

    def create(self, request: ProviderRequest) -> ProviderResult:
        image_path = str(request.payload.get("image_path", "")).strip()
        prompt = str(request.payload.get("prompt", "")).strip()
        mime_type = str(request.payload.get("mime_type", "image/jpeg")).strip()
        if not image_path:
            raise ValueError("Medical image path is required")
        if not prompt:
            raise ValueError("Medical image prompt is required")
        content = Path(image_path).read_bytes()
        if not content:
            raise ValueError("Medical image is empty")
        image_b64 = base64.b64encode(content).decode("ascii")
        return ProviderResult(
            self.client.generate(prompt, image_b64, mime_type),
            {"kind": "medical_image"},
        )
