"""OpenAI image-edit adapter for verified marketplace product references.

This module does not bill users or expose a Telegram action. Callers must
complete credit reservation and explicit quote acceptance before invocation.
"""
from __future__ import annotations

import base64
import io
from dataclasses import dataclass

from .marketplace_generation import GenerationRequest, build_product_image_prompt
from .marketplace_profiles import marketplace_profile


@dataclass(frozen=True)
class ReferenceImage:
    filename: str
    content: bytes
    mime_type: str = "image/jpeg"


def _validate_references(references: tuple[ReferenceImage, ...]) -> None:
    if not references:
        raise ValueError("Нужна хотя бы одна фотография товара.")
    if len(references) > 30:
        raise ValueError("Допускается не более 30 фотографий.")
    for ref in references:
        if not ref.content or len(ref.content) > 20 * 1024 * 1024:
            raise ValueError("Фотография пуста или превышает 20 МБ.")
        if ref.mime_type not in ("image/jpeg", "image/png", "image/webp"):
            raise ValueError("Поддерживаются только JPEG, PNG и WebP.")


def _image_file(references: tuple[ReferenceImage, ...]):
    """Return one SDK-compatible file, combining multiple views into a contact sheet."""
    if len(references) == 1:
        ref = references[0]
        extension = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}[ref.mime_type]
        stream = io.BytesIO(ref.content)
        stream.name = f"reference_1.{extension}"
        return stream

    from PIL import Image, ImageOps

    count = len(references)
    columns = 2 if count <= 4 else 3 if count <= 9 else 4
    cell_size = 768 if count <= 4 else 640 if count <= 9 else 512
    rows = (count + columns - 1) // columns
    canvas = Image.new(
        "RGB",
        (columns * cell_size, rows * cell_size),
        (239, 244, 248),
    )
    inset = 16

    for index, ref in enumerate(references):
        with Image.open(io.BytesIO(ref.content)) as source:
            image = ImageOps.exif_transpose(source).convert("RGB")
            image.thumbnail(
                (cell_size - inset * 2, cell_size - inset * 2),
                Image.Resampling.LANCZOS,
            )
        column, row = index % columns, index // columns
        x = column * cell_size + (cell_size - image.width) // 2
        y = row * cell_size + (cell_size - image.height) // 2
        canvas.paste(image, (x, y))

    stream = io.BytesIO()
    canvas.save(stream, format="JPEG", quality=90, optimize=True)
    stream.seek(0)
    stream.name = "product_reference_sheet.jpg"
    return stream


def generate_product_image(
    request: GenerationRequest,
    references: tuple[ReferenceImage, ...],
    *,
    client,
    model: str = "gpt-image-2",
    quality: str = "medium",
    shot_instruction: str | None = None,
) -> bytes:
    """Edit using source images, never text-only generation.

    Client is injected for testability. No automatic retries: avoid accidental
    duplicate provider charges. API credentials are managed by the host.
    """
    _validate_references(references)
    if len(references) != len(request.reference_file_ids):
        raise ValueError("Количество скачанных фотографий не совпадает с заданием.")
    if not model.strip():
        raise ValueError("Не задана модель генерации.")
    if quality not in {"low", "medium", "high"}:
        raise ValueError("Неизвестное качество генерации.")
    # Telegram intake accepts up to 30 images. The edit endpoint accepts at
    # most 16, so the first 16 images (the user's upload order) are the primary
    # identity references for every consistent shot in the set.
    primary_references = references[:16]
    response = client.images.edit(
        model=model,
        image=_image_file(primary_references),
        prompt=build_product_image_prompt(
            request, shot_instruction=shot_instruction
        ),
        size=marketplace_profile(request.marketplace).provider_size,
        # openai==1.x does not expose this newer field in its typed signature,
        # but forwards extra_body to the current Images API.
        extra_body={"quality": quality, "output_format": "png"},
    )
    data = getattr(response, "data", None)
    encoded = getattr(data[0], "b64_json", None) if data else None
    if not encoded:
        raise RuntimeError("Провайдер не вернул изображение.")
    try:
        result = base64.b64decode(encoded, validate=True)
    except (ValueError, TypeError) as error:
        raise RuntimeError("Некорректное изображение от провайдера.") from error
    if not result:
        raise RuntimeError("Провайдер вернул пустое изображение.")
    return result
