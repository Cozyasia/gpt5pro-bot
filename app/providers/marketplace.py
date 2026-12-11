from __future__ import annotations

import base64
import ipaddress
import re
import tempfile
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID

import httpx

from neyrobot_prod.marketplace_assets import build_infographic, format_marketplace_image
from neyrobot_prod.marketplace_generation import GenerationRequest, build_product_image_prompt
from neyrobot_prod.marketplace_image_provider import ReferenceImage, _image_file
from neyrobot_prod.marketplace_profiles import marketplace_profile
from neyrobot_prod.marketplace_studio import Marketplace, Output
from app.providers.base import CostEstimate, ProviderCapabilities, ProviderRequest, ProviderResult


def _is_public_image_url(value: str) -> bool:
    parsed = urlsplit(value)
    if parsed.scheme != "https" or not parsed.hostname:
        return False
    try:
        address = ipaddress.ip_address(parsed.hostname)
    except ValueError:
        return parsed.hostname.casefold() not in {"localhost", "localhost.localdomain"}
    return address.is_global


def _image_bytes(value: str) -> bytes:
    if value.startswith("data:"):
        header, separator, encoded = value.partition(",")
        if not separator or ";base64" not in header.casefold():
            raise RuntimeError("Comet returned an unsupported image data URL")
        try:
            content = base64.b64decode(encoded, validate=True)
        except (ValueError, TypeError) as exc:
            raise RuntimeError("Comet returned invalid image data") from exc
        if not content or len(content) > 30_000_000:
            raise RuntimeError("Comet image is empty or too large")
        return content

    if not _is_public_image_url(value):
        raise RuntimeError("Comet returned an unsafe image URL")
    chunks: list[bytes] = []
    total = 0
    try:
        with httpx.stream("GET", value, timeout=90.0, follow_redirects=True, trust_env=False) as response:
            response.raise_for_status()
            if response.url.scheme != "https" or not response.headers.get("content-type", "").casefold().startswith("image/"):
                raise RuntimeError("Comet image URL did not return an HTTPS image")
            for chunk in response.iter_bytes():
                total += len(chunk)
                if total > 30_000_000:
                    raise RuntimeError("Comet image is too large")
                chunks.append(chunk)
    except httpx.HTTPError as exc:
        raise RuntimeError(f"Could not download the Comet image: {exc}") from exc
    content = b"".join(chunks)
    if not content:
        raise RuntimeError("Comet returned an empty image")
    return content


def _write_image(directory: Path, filename: str, content: bytes) -> Path:
    destination = directory / filename
    temporary = destination.with_suffix(destination.suffix + ".tmp")
    temporary.write_bytes(content)
    temporary.replace(destination)
    return destination


class MarketplaceProvider:
    """Generate the approved main photo and separate full-frame infographic."""

    def __init__(
        self,
        client,
        *,
        model_allowlist: tuple[str, ...],
        edit_model_allowlist: tuple[str, ...],
        credits: int,
        data_dir: str,
    ):
        allowed = set(model_allowlist)
        self.model = next(
            (item.strip() for item in edit_model_allowlist if item.strip() in allowed),
            "",
        )
        self.client = client
        self.credits = max(1, int(credits))
        self.data_dir = data_dir

    @property
    def available(self) -> bool:
        return bool(self.model and getattr(self.client, "available", False))

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(frozenset({"marketplace", "image_edit"}), "comet-marketplace")

    def estimate_cost(self, request: ProviderRequest) -> CostEstimate:
        if not self.available:
            raise RuntimeError("Comet marketplace image editing is not configured")
        if not self.model:
            raise RuntimeError("No Comet image-edit model is enabled for Marketplace")
        return CostEstimate(credits=self.credits, provider_name="comet-marketplace")

    def create(self, request: ProviderRequest) -> ProviderResult:
        payload = request.payload
        try:
            marketplace = Marketplace(str(payload.get("marketplace") or ""))
        except ValueError as exc:
            raise ValueError("Выберите поддерживаемый маркетплейс.") from exc
        brief = str(payload.get("brief") or "").strip()
        asset_ids = payload.get("asset_ids")
        reference_paths = payload.get("reference_paths")
        mime_types = payload.get("reference_mime_types")
        if not brief or len(brief) > 4000:
            raise ValueError("Добавьте описание товара и подтверждённые характеристики.")
        if not isinstance(asset_ids, list) or not 1 <= len(asset_ids) <= 30:
            raise ValueError("Загрузите от 1 до 30 фотографий товара.")
        if not isinstance(reference_paths, list) or len(reference_paths) != len(asset_ids):
            raise ValueError("Не удалось подготовить фотографии товара.")
        if not isinstance(mime_types, list) or len(mime_types) != len(asset_ids):
            raise ValueError("Не удалось проверить форматы фотографий товара.")

        references: list[ReferenceImage] = []
        for index, (raw_path, raw_mime) in enumerate(zip(reference_paths, mime_types), start=1):
            path = Path(str(raw_path)).resolve()
            mime_type = str(raw_mime or "")
            if mime_type not in {"image/jpeg", "image/png", "image/webp"} or not path.is_file():
                raise ValueError("Поддерживаются только загруженные JPEG, PNG и WebP фотографии.")
            content = path.read_bytes()
            if not content or len(content) > 20_000_000:
                raise ValueError("Фотография пуста или превышает 20 МБ.")
            references.append(
                ReferenceImage(filename=f"reference-{index}{path.suffix or '.jpg'}", content=content, mime_type=mime_type)
            )

        task_id = str(UUID(str(payload.get("task_id") or "")))
        try:
            user_id = int(payload.get("user_id"))
        except (TypeError, ValueError) as exc:
            raise ValueError("Не удалось определить владельца задания.") from exc
        profile = marketplace_profile(marketplace.value)
        generation = GenerationRequest(
            output=Output.INFOGRAPHICS,
            marketplace=marketplace.value,
            reference_file_ids=tuple(str(item) for item in asset_ids),
            brief=brief,
        )
        prompt = build_product_image_prompt(
            generation,
            shot_instruction="главное фото товара целиком, крупно, по центру; чистая обложка без текста и графики",
        )

        image_file = _image_file(tuple(references))
        image_name = Path(getattr(image_file, "name", "product-reference.jpg")).name
        input_mime = references[0].mime_type if len(references) == 1 else "image/jpeg"
        try:
            with tempfile.TemporaryDirectory(prefix="neyronix-marketplace-") as temp_dir:
                reference_path = Path(temp_dir) / image_name
                image_file.seek(0)
                reference_path.write_bytes(image_file.read())
                response = self.client.edit(
                    model=self.model,
                    prompt=prompt,
                    image_path=str(reference_path),
                    mime_type=input_mime,
                    size=profile.provider_size,
                    quality="medium",
                    output_format="png",
                )
        finally:
            image_file.close()

        image_url = response.get("image_url") if isinstance(response, dict) else None
        if not isinstance(image_url, str) or not image_url:
            raise RuntimeError("Comet did not return a product image")
        main_image = format_marketplace_image(_image_bytes(image_url), marketplace.value)
        infographic = build_infographic(main_image, brief, marketplace=marketplace.value)

        task_directory = Path(self.data_dir).resolve() / "generated" / str(user_id) / f"marketplace-{task_id}"
        task_directory.mkdir(parents=True, exist_ok=True)
        main_path = _write_image(task_directory, "01-main.png", main_image)
        infographic_path = _write_image(task_directory, "02-infographic.png", infographic)
        result = {
            "marketplace": marketplace.value,
            "model": self.model,
            "images": [
                {"path": str(main_path), "name": "01-main.png", "label": "Главное фото"},
                {"path": str(infographic_path), "name": "02-infographic.png", "label": "Инфографика"},
            ],
        }
        return ProviderResult(
            result,
            {"kind": "marketplace", "provider": "comet-marketplace", "model": self.model},
        )
