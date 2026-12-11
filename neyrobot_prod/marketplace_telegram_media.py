"""Download Telegram product reference photos in the user's chosen order.

No generation or credit mutation happens in this module.
"""
from __future__ import annotations

from io import BytesIO
from pathlib import PurePosixPath

from .marketplace_generation import GenerationRequest
from .marketplace_image_provider import ReferenceImage


def _image_type(content: bytes, file_path: str) -> tuple[str, str]:
    """Return a supported MIME type and extension from the file bytes/path."""
    suffix = PurePosixPath(file_path or '').suffix.lower()
    if content.startswith(b'\xff\xd8\xff'):
        return 'image/jpeg', 'jpg'
    if content.startswith(b'\x89PNG\r\n\x1a\n'):
        return 'image/png', 'png'
    if len(content) >= 12 and content[:4] == b'RIFF' and content[8:12] == b'WEBP':
        return 'image/webp', 'webp'
    by_suffix = {
        '.jpg': ('image/jpeg', 'jpg'),
        '.jpeg': ('image/jpeg', 'jpg'),
        '.png': ('image/png', 'png'),
        '.webp': ('image/webp', 'webp'),
    }
    return by_suffix.get(suffix, ('image/jpeg', 'jpg'))


async def download_reference_images(bot, request: GenerationRequest) -> tuple[ReferenceImage, ...]:
    if not request.reference_file_ids:
        raise ValueError("Не найдены фотографии товара.")
    if len(request.reference_file_ids) > 30:
        raise ValueError("Превышен лимит фотографий.")
    images = []
    for index, file_id in enumerate(request.reference_file_ids, start=1):
        telegram_file = await bot.get_file(file_id)
        stream = BytesIO()
        await telegram_file.download_to_memory(out=stream)
        content = stream.getvalue()
        if not content or len(content) > 20 * 1024 * 1024:
            raise ValueError(f"Фотография №{index} пуста или слишком велика.")
        mime_type, extension = _image_type(
            content,
            getattr(telegram_file, 'file_path', '') or '',
        )
        images.append(
            ReferenceImage(
                filename=f"reference_{index}.{extension}",
                content=content,
                mime_type=mime_type,
            )
        )
    return tuple(images)
