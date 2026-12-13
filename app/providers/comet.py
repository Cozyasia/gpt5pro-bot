from __future__ import annotations

import time
from contextlib import nullcontext
from pathlib import Path
from typing import Any, Callable, Protocol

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
        from app.services.image_usage import record
        record("comet",model,"create",payload)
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
        from app.services.image_usage import record
        record("comet",model,"edit",payload)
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


class CometVideoClient(Protocol):
    available: bool

    def generate(
        self,
        *,
        model: str,
        prompt: str,
        input_reference_path: str | None = None,
        mime_type: str = "image/png",
        seconds: int = 5,
        size: str = "1280x720",
        output_path: str | None = None,
    ) -> dict[str, Any]: ...


def _video_task_id(payload: Any) -> str:
    if not isinstance(payload, dict):
        return ""
    direct = payload.get("id") or payload.get("task_id")
    if isinstance(direct, str) and direct.strip():
        return direct.strip()
    nested = payload.get("data")
    if isinstance(nested, dict):
        value = nested.get("id") or nested.get("task_id")
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _video_status(payload: Any) -> str:
    if not isinstance(payload, dict):
        return ""
    value = payload.get("status")
    if isinstance(value, str) and value.strip():
        return value.strip().lower()
    nested = payload.get("data")
    if isinstance(nested, dict):
        value = nested.get("status") or nested.get("task_status")
        if isinstance(value, str) and value.strip():
            return value.strip().lower()
    return ""


def _video_url(payload: Any) -> str:
    if not isinstance(payload, dict):
        return ""
    for key in ("video_url", "url", "output_url"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    nested = payload.get("data")
    if isinstance(nested, dict):
        return _video_url(nested)
    return ""


class CometOpenAIVideoClient:
    """Adapter for Comet's asynchronous multipart /v1/videos workflow.

    The first Web video room deliberately supports one image reference and a
    prompt. The provider task is polled server-side so browser clients never
    receive the Comet API key or need to understand provider-specific status
    payloads.
    """

    def __init__(self, api_key: str, base_url: str, timeout_s: float = 600.0, poll_s: float = 10.0):
        self.api_key = api_key.strip()
        self.base_url = base_url.rstrip("/")
        self.timeout_s = max(30.0, float(timeout_s))
        self.poll_s = max(1.0, float(poll_s))

    @property
    def available(self) -> bool:
        return bool(self.api_key)

    def generate(
        self,
        *,
        model: str,
        prompt: str,
        input_reference_path: str | None = None,
        mime_type: str = "image/png",
        seconds: int = 5,
        size: str = "1280x720",
        output_path: str | None = None,
        provider_task_id: str | None = None,
        on_update: Callable[[dict[str, str]], None] | None = None,
    ) -> dict[str, Any]:
        if not self.available:
            raise RuntimeError("Comet video provider is not configured")
        clean_prompt = prompt.strip()
        if not clean_prompt:
            raise ValueError("Video prompt is required")
        if (
            not provider_task_id
            and input_reference_path
            and not Path(input_reference_path).is_file()
        ):
            raise RuntimeError("Uploaded reference image is unavailable")
        if seconds < 4 or seconds > 30:
            raise ValueError("Video duration must be between 4 and 30 seconds")

        def notify(task_id: str, payload: dict[str, Any]) -> None:
            if on_update is None:
                return
            update = {
                "provider_task_id": task_id,
                "status": _video_status(payload) or "queued",
            }
            try:
                on_update(update)
            except Exception as exc:
                raise CometVideoTaskPending(
                    task_id,
                    update["status"],
                    "Could not persist the provider task state",
                ) from exc

        task_id = str(provider_task_id or "").strip()
        if task_id:
            latest: dict[str, Any] = {}
            notify(task_id, {"status": "resuming"})
        else:
            data = {
                "model": model,
                "prompt": clean_prompt,
                "seconds": str(seconds),
                "size": size,
            }
            reference_context = (
                open(input_reference_path, "rb")
                if input_reference_path
                else nullcontext(None)
            )
            try:
                with reference_context as reference_handle:
                    files = None
                    if reference_handle is not None:
                        files = {"input_reference": ("reference", reference_handle, mime_type)}
                    response = httpx.post(
                        f"{self.base_url}/v1/videos",
                        headers={
                            "Authorization": f"Bearer {self.api_key}",
                            "Accept": "application/json",
                        },
                        data=data,
                        files=files,
                        timeout=min(self.timeout_s, 90.0),
                        follow_redirects=True,
                        trust_env=False,
                    )
                    response.raise_for_status()
                    created = response.json()
            except FileNotFoundError as exc:
                raise RuntimeError("Uploaded reference image is unavailable") from exc
            except httpx.HTTPStatusError as exc:
                if on_update is not None and (exc.response.status_code >= 500 or exc.response.status_code == 408):
                    raise CometVideoSubmissionUnknown() from exc
                detail = exc.response.text[:400].replace("\n", " ")
                raise RuntimeError(f"Comet video request failed ({exc.response.status_code}): {detail}") from exc
            except (httpx.HTTPError, ValueError) as exc:
                if on_update is not None:
                    raise CometVideoSubmissionUnknown() from exc
                raise RuntimeError(f"Comet video request failed: {exc}") from exc

            task_id = _video_task_id(created)
            if not task_id:
                if on_update is not None:
                    raise CometVideoSubmissionUnknown()
                raise RuntimeError("Comet returned no video task id")
            latest = created if isinstance(created, dict) else {}
            notify(task_id, latest)

        deadline = time.monotonic() + self.timeout_s
        terminal = {"completed", "succeeded", "success", "failed", "error"}
        while True:
            status = _video_status(latest)
            if status in terminal:
                break
            if time.monotonic() >= deadline:
                raise CometVideoTaskPending(task_id, status or "processing", "Provider polling deadline reached")
            time.sleep(self.poll_s)
            try:
                response = httpx.get(
                    f"{self.base_url}/v1/videos/{task_id}",
                    headers={"Authorization": f"Bearer {self.api_key}", "Accept": "application/json"},
                    timeout=min(self.timeout_s, 60.0),
                    follow_redirects=True,
                    trust_env=False,
                )
                response.raise_for_status()
                payload = response.json()
            except httpx.HTTPStatusError as exc:
                raise CometVideoTaskPending(
                    task_id,
                    _video_status(latest) or "processing",
                    f"Comet status endpoint returned HTTP {exc.response.status_code}",
                ) from exc
            except (httpx.HTTPError, ValueError) as exc:
                raise CometVideoTaskPending(
                    task_id,
                    _video_status(latest) or "processing",
                    "Comet status could not be reached",
                ) from exc
            latest = payload if isinstance(payload, dict) else {}
            notify(task_id, latest)

        status = _video_status(latest)
        if status in {"failed", "error"}:
            message = latest.get("error") or latest.get("message") or "Comet video task failed"
            if isinstance(message, dict):
                message = message.get("message") or message.get("type") or "Comet video task failed"
            raise RuntimeError(str(message)[:400])

        video_url = _video_url(latest)
        result: dict[str, Any] = {
            "model": model,
            "provider_task_id": task_id,
            "video_url": video_url or None,
            "seconds": seconds,
            "size": size,
        }
        if output_path and video_url:
            try:
                notify(task_id, {"status": "downloading"})
                saved_path = Path(output_path)
                saved_path.parent.mkdir(parents=True, exist_ok=True)
                media = httpx.get(video_url, timeout=min(self.timeout_s, 180.0), follow_redirects=True, trust_env=False)
                media.raise_for_status()
                saved_path.write_bytes(media.content)
                result["video_path"] = str(saved_path)
                notify(task_id, {"status": "downloaded"})
            except (httpx.HTTPError, OSError) as exc:
                if on_update is not None:
                    raise CometVideoTaskPending(
                        task_id,
                        "completed",
                        "Comet finished the video, but downloading it failed; retrying the same task",
                    ) from exc
                # The signed provider URL is still useful for this first room;
                # the Web task result can fall back to it if local persistence
                # is temporarily unavailable.
                result["storage_warning"] = str(exc)[:180]
        if not result.get("video_url") and not result.get("video_path"):
            raise RuntimeError("Comet completed the video task without a video result")
        return result


class CometVideoSubmissionUnknown(RuntimeError):
    """POST may have been accepted; do not repeat or release the hold blindly."""

    def __init__(self):
        super().__init__("Не удалось подтвердить приём задачи провайдером. Не запускайте её повторно; обратитесь в поддержку для проверки операции.")


class CometVideoTaskPending(RuntimeError):
    """Comet accepted the video, but its final state is not yet known."""

    def __init__(self, provider_task_id: str, status: str, reason: str):
        self.provider_task_id = str(provider_task_id)
        self.status = str(status or "processing")
        super().__init__(
            f"Comet video task {self.provider_task_id} is still unresolved "
            f"(status={self.status}; {reason})"
        )


class CometVideoProvider:
    """Model-aware asynchronous video room backed by Comet's Seedance route."""

    def __init__(
        self,
        client: CometVideoClient,
        model_allowlist: tuple[str, ...] = (),
        credits: int = 45,
        enabled: bool = True,
        provider_name: str = "comet-video",
    ):
        self.client = client
        self.model_allowlist = frozenset(item.strip() for item in model_allowlist if item.strip())
        self.credits = max(1, int(credits))
        self.enabled = bool(enabled)
        self.provider_name = provider_name

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(frozenset({"video", "image-to-video", "text-to-video", "comet"}), self.provider_name)

    @property
    def available(self) -> bool:
        return self.enabled and bool(getattr(self.client, "available", False)) and bool(self.model_allowlist)

    def _provider_model(self, payload: dict[str, Any]) -> str:
        model_id = str(payload.get("model_id") or "").strip()
        provider_model = model_id.removeprefix("comet:")
        if not provider_model or provider_model not in self.model_allowlist:
            raise ValueError("This Comet video model is not enabled for the Web room")
        return provider_model

    def estimate_cost(self, request: ProviderRequest) -> CostEstimate:
        self._provider_model(request.payload)
        return CostEstimate(credits=self.credits, provider_name=self.provider_name)

    def create(self, request: ProviderRequest) -> ProviderResult:
        provider_model = self._provider_model(request.payload)
        prompt = str(request.payload.get("prompt") or "").strip()
        if not prompt:
            raise ValueError("Video prompt is required")
        try:
            seconds = int(request.payload.get("seconds") or 5)
        except (TypeError, ValueError) as exc:
            raise ValueError("Video duration must be an integer") from exc
        output = self.client.generate(
            model=provider_model,
            prompt=prompt,
            input_reference_path=str(request.payload.get("reference_path") or "").strip() or None,
            mime_type=str(request.payload.get("mime_type") or "image/png"),
            seconds=seconds,
            size=str(request.payload.get("size") or "1280x720"),
            output_path=str(request.payload.get("output_path") or "").strip() or None,
            provider_task_id=str((request.payload.get("provider_progress") or {}).get("provider_task_id") or "") or None,
            on_update=request.on_provider_update,
        )
        return ProviderResult(
            output,
            {
                "kind": "video",
                "model": provider_model,
                "provider": self.provider_name,
                "operation": "image-to-video" if request.payload.get("reference_path") else "text-to-video",
            },
        )
