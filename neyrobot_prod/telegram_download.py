"""Retrying download of incoming Telegram files (free operation, safe to retry).

Only ``TimedOut`` is retried. Other errors (file too big, bad file id, forbidden)
are final and are raised immediately. Each attempt uses a fresh buffer so a
half-written download can never leak into the result. Never log file contents.
"""
from __future__ import annotations

import asyncio
import logging
from io import BytesIO
from typing import Awaitable, Callable

from telegram.error import TimedOut

log = logging.getLogger("gpt-bot")

DEFAULT_ATTEMPTS = 3
BACKOFF_STEP_S = 1.5


async def download_media_bytes(
    bot,
    file_id: str,
    *,
    attempts: int = DEFAULT_ATTEMPTS,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    label: str = "media",
) -> bytes:
    attempts = max(1, int(attempts))
    last_error: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            tg_file = await bot.get_file(file_id)
            buf = BytesIO()
            await tg_file.download_to_memory(out=buf)
            return buf.getvalue()
        except TimedOut as exc:
            last_error = exc
            log.warning("telegram download timeout label=%s attempt=%s/%s", label, attempt, attempts)
            if attempt < attempts:
                await sleep(BACKOFF_STEP_S * attempt)
    raise last_error if last_error is not None else RuntimeError(f"Telegram download failed: {label}")
