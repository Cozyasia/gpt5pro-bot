"""Crypto Pay API responses: parse JSON or explain what came back instead.

The token is sent only in a request header and never appears in these messages.
"""
from __future__ import annotations

from typing import Any


class CryptoApiUnavailable(RuntimeError):
    """Crypto Pay answered with something other than its JSON envelope."""


def parse_response(response: Any) -> dict[str, Any]:
    try:
        data = response.json()
    except ValueError:
        content_type = response.headers.get("content-type", "") or "no content-type"
        preview = " ".join(str(response.text or "")[:120].split())
        raise CryptoApiUnavailable(
            f"CryptoBot HTTP {response.status_code}, {content_type}: {preview!r}"
        ) from None
    if not isinstance(data, dict):
        raise CryptoApiUnavailable(f"CryptoBot HTTP {response.status_code}: unexpected JSON {type(data).__name__}")
    return data
