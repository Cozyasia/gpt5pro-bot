from __future__ import annotations

import base64
import json
import os
from pathlib import Path
from typing import Any, Protocol

import httpx

from app.providers.base import CostEstimate, ProviderCapabilities, ProviderRequest, ProviderResult


class SelfieClient(Protocol):
    available: bool

    def generate(self, image_bytes: bytes, prompt: str, mime_type: str = "image/jpeg") -> tuple[bytes, str]: ...


_PRESET_PROMPTS = {
    "celebrity": "Create a realistic fan selfie with the named celebrity or public figure.",
    "character": "Create a realistic fan selfie with the named movie character or fictional character.",
    "movie": "Create a realistic red-carpet movie premiere selfie with the named celebrity or actor.",
    "luxury": "Create a realistic premium travel selfie with the named celebrity or public figure at a luxury hotel, yacht, resort or destination.",
    "ads": "Create a premium advertising-style AI selfie/poster scene with the user and the named celebrity or character, without implying a real endorsement.",
    "custom": "Create a realistic staged AI selfie scene according to the user's description.",
}


def build_selfie_prompt(prompt: str, preset: str = "celebrity") -> str:
    user_prompt = (prompt or "").strip()[:2_000]
    preset_line = _PRESET_PROMPTS.get((preset or "celebrity").strip().lower(), _PRESET_PROMPTS["custom"])
    request_line = user_prompt or "a friendly celebrity selfie in a natural city location"
    return (
        "Edit the uploaded user's selfie into one new photorealistic AI-generated image. "
        "Preserve the user's face identity, natural likeness, age, hair and proportions. "
        "Use a believable iPhone selfie perspective, natural lighting, realistic skin and coherent depth. "
        "This is a fictional fan scene, not documentary evidence, endorsement, news or political support. "
        "Do not use fake endorsement, news or political-support framing. "
        "No text, captions, watermarks, logos, UI overlays, duplicate faces or distorted hands. "
        f"Scene type: {preset_line} "
        f"User's scene request: {request_line}. "
        "Keep the final composition suitable for a vertical social photo, approximately 4:5."
    )


def _extract_image_bytes(payload: Any) -> tuple[bytes, str] | None:
    if isinstance(payload, dict):
        for key in ("b64_json", "base64", "data"):
            value = payload.get(key)
            if isinstance(value, str) and len(value) > 100:
                try:
                    return base64.b64decode(value), "image/png"
                except (ValueError, base64.binascii.Error):
                    pass
        for key in ("image", "generated_image", "output", "content", "candidates", "data", "result", "response"):
            result = _extract_image_bytes(payload.get(key))
            if result:
                return result
        url = payload.get("url")
        if isinstance(url, str) and url.startswith(("https://", "http://")):
            return None
        for value in payload.values():
            result = _extract_image_bytes(value)
            if result:
                return result
    elif isinstance(payload, list):
        for value in payload:
            result = _extract_image_bytes(value)
            if result:
                return result
    return None


class OpenAISelfieClient:
    def __init__(self, api_key: str, base_url: str = "", model: str = "gpt-image-1"):
        self.api_key = api_key.strip()
        self.base_url = (base_url.strip() or "https://api.openai.com/v1").rstrip("/")
        self.model = model.strip() or "gpt-image-1"
        self.timeout = float(os.getenv("SELFIE_IMAGE_TIMEOUT_S", "600") or 600)
        self.available = bool(self.api_key)

    def generate(self, image_bytes: bytes, prompt: str, mime_type: str = "image/jpeg") -> tuple[bytes, str]:
        if not self.available:
            raise RuntimeError("Selfie image provider is not configured")
        headers = {"Authorization": f"Bearer {self.api_key}", "Accept": "application/json"}
        data = {
            "model": self.model,
            "prompt": prompt,
            "n": "1",
            "size": os.getenv("SELFIE_IMAGE_SIZE", "1024x1536"),
        }
        extension = "jpg" if mime_type == "image/jpeg" else "png"
        files = {"image": (f"selfie.{extension}", image_bytes, mime_type)}
        try:
            with httpx.Client(timeout=httpx.Timeout(self.timeout, connect=30.0), follow_redirects=True) as client:
                response = client.post(f"{self.base_url}/images/edits", headers=headers, data=data, files=files)
                if response.status_code >= 400:
                    detail = response.text[:900].replace("\n", " ")
                    raise RuntimeError(f"Image edit provider returned HTTP {response.status_code}: {detail}")
                payload = response.json()
                item = (payload.get("data") or [{}])[0]
                encoded = item.get("b64_json") if isinstance(item, dict) else None
                if encoded:
                    return base64.b64decode(encoded), "image/png"
                url = item.get("url") if isinstance(item, dict) else None
                if url:
                    downloaded = client.get(url)
                    downloaded.raise_for_status()
                    return downloaded.content, downloaded.headers.get("content-type", "image/png").split(";", 1)[0]
                raise RuntimeError("Image edit provider returned no image")
        except httpx.TimeoutException as exc:
            raise RuntimeError(f"Selfie image generation timed out after {self.timeout:g}s") from exc


class CometSelfieClient:
    """Gemini/Nano Banana-compatible Comet route used by the Telegram bot."""

    def __init__(self, api_key: str, base_url: str, model: str):
        self.api_key = api_key.strip()
        self.base_url = (base_url.strip() or "https://api.cometapi.com").rstrip("/")
        self.model = model.strip() or "gemini-2.5-flash-image"
        self.timeout = float(os.getenv("COMET_IMAGE_EDIT_TIMEOUT_S", "600") or 600)
        self.available = bool(self.api_key)

    def generate(self, image_bytes: bytes, prompt: str, mime_type: str = "image/jpeg") -> tuple[bytes, str]:
        encoded = base64.b64encode(image_bytes).decode("ascii")
        payload = {
            "contents": [{
                "role": "user",
                "parts": [
                    {"text": prompt},
                    {"inlineData": {"mimeType": mime_type, "data": encoded}},
                ],
            }],
            "generationConfig": {"responseModalities": ["TEXT", "IMAGE"]},
        }
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        }
        path = os.getenv("COMET_IMAGE_EDIT_PATH", "/v1beta/models/{model}:generateContent").strip()
        path = path.replace("{model}", self.model)
        try:
            with httpx.Client(timeout=httpx.Timeout(self.timeout, connect=40.0), follow_redirects=True) as client:
                response = client.post(f"{self.base_url}{path}", headers=headers, json=payload)
                if response.status_code >= 400:
                    detail = response.text[:900].replace("\n", " ")
                    raise RuntimeError(f"Comet image edit returned HTTP {response.status_code}: {detail}")
                result = _extract_image_bytes(response.json())
                if result:
                    return result
                raise RuntimeError(f"Comet image edit returned no image: {json.dumps(response.json(), ensure_ascii=False)[:700]}")
        except httpx.TimeoutException as exc:
            raise RuntimeError(f"Comet image generation timed out after {self.timeout:g}s") from exc


class SelfieProvider:
    def __init__(self, client: SelfieClient, provider_name: str = "selfie"):
        self.client = client
        self.provider_name = provider_name

    @classmethod
    def from_env(cls) -> "SelfieProvider":
        comet_key = os.getenv("COMET_API_KEY", "").strip()
        if comet_key:
            client: SelfieClient = CometSelfieClient(
                comet_key,
                os.getenv("COMET_BASE_URL", "https://api.cometapi.com"),
                os.getenv("COMET_IMAGE_EDIT_MODEL", "gemini-2.5-flash-image"),
            )
            return cls(client, provider_name="comet-nano-banana")
        client = OpenAISelfieClient(
            os.getenv("OPENAI_IMAGE_KEY", "").strip() or os.getenv("OPENAI_API_KEY", "").strip(),
            os.getenv("OPENAI_BASE_URL", ""),
            os.getenv("OPENAI_IMAGE_MODEL", "gpt-image-1"),
        )
        return cls(client, provider_name="openai-image-edit")

    @property
    def available(self) -> bool:
        return bool(getattr(self.client, "available", False))

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(frozenset({"image", "selfie"}), self.provider_name)

    def estimate_cost(self, request: ProviderRequest) -> CostEstimate:
        return CostEstimate(credits=15, provider_name=self.provider_name)

    def create(self, request: ProviderRequest) -> ProviderResult:
        payload = request.payload
        prompt = build_selfie_prompt(str(payload.get("prompt", "")), str(payload.get("preset", "celebrity")))
        reference_path = Path(str(payload.get("reference_path", "")))
        output_path_value = str(payload.get("output_path", "")).strip()
        output_path = Path(output_path_value) if output_path_value else None
        if not reference_path.is_file():
            raise ValueError("Uploaded selfie reference was not found")
        if output_path is None:
            raise ValueError("Selfie output path is required")
        output_path.parent.mkdir(parents=True, exist_ok=True)
        mime_type = str(payload.get("mime_type", "image/jpeg"))
        result_bytes, result_mime = self.client.generate(reference_path.read_bytes(), prompt, mime_type)
        output_path.write_bytes(result_bytes)
        return ProviderResult(
            {"image_path": str(output_path), "mime_type": result_mime, "size_bytes": len(result_bytes)},
            {"kind": "selfie", "preset": payload.get("preset", "celebrity")},
        )
