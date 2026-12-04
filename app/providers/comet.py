from __future__ import annotations

from typing import Any, Protocol

import httpx

from app.providers.base import CostEstimate, ProviderCapabilities, ProviderRequest, ProviderResult


class CometTextClient(Protocol):
    available: bool

    def generate(
        self,
        *,
        model: str,
        prompt: str,
        messages: list[dict[str, Any]] | None = None,
        system: str | None = None,
    ) -> str: ...


def _content_to_text(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        parts: list[str] = []
        for item in value:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                text = item.get("text") or item.get("content")
                if isinstance(text, str):
                    parts.append(text)
        return "".join(parts)
    return ""


class CometOpenAITextClient:
    """Small server-side adapter for Comet's OpenAI-compatible text endpoint."""

    def __init__(self, api_key: str, base_url: str, timeout_s: float = 600.0):
        self.api_key = api_key.strip()
        self.base_url = base_url.rstrip("/")
        self.timeout_s = timeout_s

    @property
    def available(self) -> bool:
        return bool(self.api_key)

    def generate(
        self,
        *,
        model: str,
        prompt: str,
        messages: list[dict[str, Any]] | None = None,
        system: str | None = None,
    ) -> str:
        if not self.available:
            raise RuntimeError("Comet provider is not configured")
        clean_prompt = prompt.strip()
        if not clean_prompt and not messages:
            raise ValueError("Text prompt is required")
        request_messages: list[dict[str, Any]] = []
        if system and system.strip():
            request_messages.append({"role": "system", "content": system.strip()})
        if messages:
            request_messages.extend(
                {
                    "role": str(message.get("role") or "user"),
                    "content": _content_to_text(message.get("content")),
                }
                for message in messages
                if isinstance(message, dict) and _content_to_text(message.get("content")).strip()
            )
        if not request_messages:
            request_messages.append({"role": "user", "content": clean_prompt})

        try:
            response = httpx.post(
                f"{self.base_url}/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                },
                json={"model": model, "messages": request_messages},
                timeout=self.timeout_s,
                follow_redirects=True,
                trust_env=False,
            )
            response.raise_for_status()
            payload = response.json()
        except httpx.HTTPStatusError as exc:
            # Do not echo response headers or credentials. The body is capped for
            # useful provider diagnostics while keeping task errors compact.
            detail = exc.response.text[:400].replace("\n", " ")
            raise RuntimeError(f"Comet request failed ({exc.response.status_code}): {detail}") from exc
        except (httpx.HTTPError, ValueError) as exc:
            raise RuntimeError(f"Comet request failed: {exc}") from exc

        try:
            content = _content_to_text(payload["choices"][0]["message"]["content"]).strip()
        except (KeyError, IndexError, TypeError) as exc:
            raise RuntimeError("Comet returned an unexpected text response") from exc
        if not content:
            raise RuntimeError("Comet returned an empty text response")
        return content


class CometTextProvider:
    """Model-aware text room backed by the allowlisted Comet models."""

    def __init__(
        self,
        client: CometTextClient,
        model_allowlist: tuple[str, ...] = (),
        credits: int = 2,
        provider_name: str = "comet-text",
    ):
        self.client = client
        self.model_allowlist = frozenset(item.strip() for item in model_allowlist if item.strip())
        self.credits = max(1, int(credits))
        self.provider_name = provider_name

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(frozenset({"text", "comet"}), self.provider_name)

    @property
    def available(self) -> bool:
        return bool(getattr(self.client, "available", False)) and bool(self.model_allowlist)

    def _provider_model(self, payload: dict[str, Any]) -> str:
        model_id = str(payload.get("model_id") or "").strip()
        provider_model = model_id.removeprefix("comet:")
        if not provider_model or provider_model not in self.model_allowlist:
            raise ValueError("This Comet text model is not enabled for the Web room")
        return provider_model

    def estimate_cost(self, request: ProviderRequest) -> CostEstimate:
        self._provider_model(request.payload)
        return CostEstimate(credits=self.credits, provider_name=self.provider_name)

    def create(self, request: ProviderRequest) -> ProviderResult:
        provider_model = self._provider_model(request.payload)
        prompt = str(request.payload.get("prompt") or "").strip()
        messages = request.payload.get("messages")
        if messages is not None and not isinstance(messages, list):
            raise ValueError("messages must be a list")
        output = self.client.generate(
            model=provider_model,
            prompt=prompt,
            messages=messages,
            system=str(request.payload.get("system") or "").strip() or None,
        )
        return ProviderResult(
            output,
            {"kind": "text", "model": provider_model, "provider": self.provider_name},
        )


class CometImageClient(Protocol):
    available: bool

    def generate(
        self,
        *,
        model: str,
        prompt: str,
        size: str = "1024x1024",
        quality: str = "low",
        output_format: str = "png",
    ) -> dict[str, Any]: ...

    def edit(
        self,
        *,
        model: str,
        prompt: str,
        image_path: str,
        mime_type: str,
        size: str = "1024x1024",
        quality: str = "low",
        output_format: str = "png",
    ) -> dict[str, Any]: ...


def _image_result(payload: Any, *, output_format: str = "png") -> dict[str, Any]:
    """Normalize Comet's OpenAI-compatible image response to a Web result."""
    if not isinstance(payload, dict):
        raise RuntimeError("Comet returned an unexpected image response")
    data = payload.get("data")
    if not isinstance(data, list) or not data or not isinstance(data[0], dict):
        raise RuntimeError("Comet returned no image data")
    item = data[0]
    url = item.get("url") or item.get("image_url")
    if isinstance(url, str) and url.strip():
        return {"image_url": url.strip()}
    encoded = item.get("b64_json")
    if isinstance(encoded, str) and encoded.strip():
        normalized_format = output_format.strip().lower() or "png"
        if normalized_format == "jpg":
            normalized_format = "jpeg"
        return {"image_url": f"data:image/{normalized_format};base64,{encoded.strip()}"}
    raise RuntimeError("Comet returned an image without URL or base64 data")


class CometOpenAIImageClient:
    """Adapter for Comet image models using the documented generations route."""

    def __init__(self, api_key: str, base_url: str, timeout_s: float = 600.0):
        self.api_key = api_key.strip()
        self.base_url = base_url.rstrip("/")
        self.timeout_s = timeout_s

    @property
    def available(self) -> bool:
        return bool(self.api_key)

    def generate(
        self,
        *,
        model: str,
        prompt: str,
        size: str = "1024x1024",
        quality: str = "low",
        output_format: str = "png",
    ) -> dict[str, Any]:
        if not self.available:
            raise RuntimeError("Comet provider is not configured")
        clean_prompt = prompt.strip()
        if not clean_prompt:
            raise ValueError("Image prompt is required")
        request_payload = {
            "model": model,
            "prompt": clean_prompt,
            "n": 1,
            "size": size,
            "quality": quality,
            "output_format": output_format,
        }
        try:
            response = httpx.post(
                f"{self.base_url}/v1/images/generations",
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                },
                json=request_payload,
                timeout=self.timeout_s,
                follow_redirects=True,
                trust_env=False,
            )
            response.raise_for_status()
            payload = response.json()
        except httpx.HTTPStatusError as exc:
            detail = exc.response.text[:400].replace("\n", " ")
            raise RuntimeError(f"Comet image request failed ({exc.response.status_code}): {detail}") from exc
        except (httpx.HTTPError, ValueError) as exc:
            raise RuntimeError(f"Comet image request failed: {exc}") from exc
        result = _image_result(payload, output_format=output_format)
        result["model"] = model
        result["output_format"] = output_format
        return result

    def edit(
        self,
        *,
        model: str,
        prompt: str,
        image_path: str,
        mime_type: str,
        size: str = "1024x1024",
        quality: str = "low",
        output_format: str = "png",
    ) -> dict[str, Any]:
        if not self.available:
            raise RuntimeError("Comet provider is not configured")
        clean_prompt = prompt.strip()
        if not clean_prompt:
            raise ValueError("Image edit prompt is required")
        try:
            with open(image_path, "rb") as image_handle:
                files = {"image": ("reference", image_handle, mime_type)}
                data = {
                    "model": model,
                    "prompt": clean_prompt,
                    "n": "1",
                    "size": size,
                    "quality": quality,
                    "output_format": output_format,
                }
                response = httpx.post(
                    f"{self.base_url}/v1/images/edits",
                    headers={
                        "Authorization": f"Bearer {self.api_key}",
                        "Accept": "application/json",
                    },
                    data=data,
                    files=files,
                    timeout=self.timeout_s,
                    follow_redirects=True,
                    trust_env=False,
                )
            response.raise_for_status()
            payload = response.json()
        except FileNotFoundError as exc:
            raise RuntimeError("Uploaded reference image is unavailable") from exc
        except httpx.HTTPStatusError as exc:
            detail = exc.response.text[:400].replace("\n", " ")
            raise RuntimeError(f"Comet image edit failed ({exc.response.status_code}): {detail}") from exc
        except (httpx.HTTPError, ValueError) as exc:
            raise RuntimeError(f"Comet image edit failed: {exc}") from exc
        result = _image_result(payload, output_format=output_format)
        result["model"] = model
        result["output_format"] = output_format
        result["operation"] = "edit"
        return result


class CometImageProvider:
    """Model-aware image room for the verified Comet generations route."""

    def __init__(
        self,
        client: CometImageClient,
        model_allowlist: tuple[str, ...] = (),
        edit_model_allowlist: tuple[str, ...] = (),
        credits: int = 12,
        provider_name: str = "comet-images",
    ):
        self.client = client
        self.model_allowlist = frozenset(item.strip() for item in model_allowlist if item.strip())
        self.edit_model_allowlist = frozenset(item.strip() for item in edit_model_allowlist if item.strip())
        self.credits = max(1, int(credits))
        self.provider_name = provider_name

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(frozenset({"image", "comet"}), self.provider_name)

    @property
    def available(self) -> bool:
        return bool(getattr(self.client, "available", False)) and bool(self.model_allowlist)

    def _provider_model(self, payload: dict[str, Any]) -> str:
        model_id = str(payload.get("model_id") or "").strip()
        provider_model = model_id.removeprefix("comet:")
        if not provider_model or provider_model not in self.model_allowlist:
            raise ValueError("This Comet image model is not enabled for the Web room")
        return provider_model

    def estimate_cost(self, request: ProviderRequest) -> CostEstimate:
        self._provider_model(request.payload)
        return CostEstimate(credits=self.credits, provider_name=self.provider_name)

    def create(self, request: ProviderRequest) -> ProviderResult:
        provider_model = self._provider_model(request.payload)
        prompt = str(request.payload.get("prompt") or "").strip()
        if not prompt:
            raise ValueError("Image prompt is required")
        size = str(request.payload.get("size") or "1024x1024").strip()
        quality = str(request.payload.get("quality") or "low").strip()
        output_format = str(request.payload.get("output_format") or "png").strip()
        reference_path = str(request.payload.get("reference_path") or "").strip()
        if reference_path:
            if provider_model not in self.edit_model_allowlist:
                raise ValueError("This Comet image model does not support Web reference editing")
            output = self.client.edit(
                model=provider_model,
                prompt=prompt,
                image_path=reference_path,
                mime_type=str(request.payload.get("mime_type") or "image/png"),
                size=size,
                quality=quality,
                output_format=output_format,
            )
        else:
            output = self.client.generate(
                model=provider_model,
                prompt=prompt,
                size=size,
                quality=quality,
                output_format=output_format,
            )
        return ProviderResult(
            output,
            {
                "kind": "image",
                "model": provider_model,
                "provider": self.provider_name,
                "operation": "edit" if reference_path else "generate",
            },
        )
