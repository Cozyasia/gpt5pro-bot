"""Default HTTP timeouts for the Telegram Bot API client.

python-telegram-bot uses very short defaults (5 s for read/write/connect/pool,
20 s for media uploads). On Render these cause ``TimedOut`` / ``WriteTimeout``
while the bot downloads user voice/photos or uploads reference images. Calls
that pass an explicit timeout (for example video delivery) keep their own value.

Every value can be overridden with a non-secret environment variable; invalid or
out-of-range values fall back to the default instead of raising at startup.
"""
from __future__ import annotations

import math
import os
from typing import Mapping, Optional

MIN_TIMEOUT_S = 1.0
MAX_TIMEOUT_S = 600.0

# name -> (environment variable, default seconds)
_SETTINGS = {
    "connect": ("TELEGRAM_CONNECT_TIMEOUT_S", 20.0),
    "read": ("TELEGRAM_READ_TIMEOUT_S", 60.0),
    "write": ("TELEGRAM_WRITE_TIMEOUT_S", 30.0),
    "media_write": ("TELEGRAM_MEDIA_WRITE_TIMEOUT_S", 180.0),
    "pool": ("TELEGRAM_POOL_TIMEOUT_S", 30.0),
}


def _parse(raw: Optional[str], default: float) -> float:
    try:
        value = float(str(raw).strip())
    except (TypeError, ValueError):
        return default
    if not math.isfinite(value) or value < MIN_TIMEOUT_S or value > MAX_TIMEOUT_S:
        return default
    return value


def telegram_timeouts(env: Optional[Mapping[str, str]] = None) -> dict:
    """Return the effective timeouts in seconds, keyed by setting name."""
    source = os.environ if env is None else env
    return {name: _parse(source.get(var), default) for name, (var, default) in _SETTINGS.items()}


def apply_telegram_timeouts(builder, env: Optional[Mapping[str, str]] = None):
    """Set the timeouts on a python-telegram-bot ``ApplicationBuilder`` and return it."""
    t = telegram_timeouts(env)
    return (
        builder.connect_timeout(t["connect"])
        .read_timeout(t["read"])
        .write_timeout(t["write"])
        .media_write_timeout(t["media_write"])
        .pool_timeout(t["pool"])
    )
