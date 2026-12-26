import json
import logging
import time
from pathlib import Path
from urllib.parse import urlsplit
from .voice_catalog import Voice, preview_key
from .voice_quality_test import SAMPLE, INSTRUCTIONS
from .russian_voice_providers import comet_eleven_submit, comet_eleven_status
from .voice_preview_io import disk_lock, write_json

MAX_BYTES = 8 * 1024 * 1024

def prepare_comet_preview(directory, client, key, voice_id, *, confirm=False, before_submit=None, validate_audio=None):
    root = Path(directory)
    root.mkdir(parents=True, exist_ok=True)
    voice = Voice("comet", "eleven_v4", voice_id, voice_id)
    stem = preview_key(voice, SAMPLE, INSTRUCTIONS)
    with disk_lock(root / (stem + ".lock")):
        return _prepare(root, stem, client, key, voice_id, confirm, before_submit, validate_audio)


def _prepare(root, stem, client, key, voice_id, confirm, before_submit, validate_audio):
    audio = root / (stem + ".mp3")
    receipt = root / (stem + ".task.json")
    if audio.is_file() and 0 < audio.stat().st_size <= MAX_BYTES:
        if validate_audio is None:
            return audio
        try:
            validate_audio(audio)
        except ValueError:
            if not receipt.exists():
                raise RuntimeError("Invalid paid cache without receipt; reconciliation required")
            audio.replace(audio.with_suffix(".invalid"))
        else:
            return audio
    if not confirm and not receipt.exists():
        return None
    if receipt.exists():
        task = json.loads(receipt.read_text())["id"]
        if not task:
            raise RuntimeError("Previous submission uncertain; manual reconciliation required")
    else:
        if not key:
            raise ValueError("Missing Comet API key")
        if before_submit is not None:
            before_submit()
        write_json(receipt, {"id": None})
        task = comet_eleven_submit(client, key, voice_id, SAMPLE)
        write_json(receipt, {"id": task})
    for _ in range(20):
        metadata = {}
        try:
            url = comet_eleven_status(client, key, task, metadata=metadata)
        finally:
            if "provider_cost_usd" in metadata:
                write_json(receipt, {"id": task, **metadata})
        if url:
            parsed = urlsplit(url)
            host = parsed.hostname or ""
            if parsed.scheme != "https" or parsed.username or parsed.password or parsed.port not in (None, 443):
                raise ValueError("Invalid speech output URL")
            if not (host in ("runwayml.com", "dnznrvs05pmza.cloudfront.net") or host.endswith(".runwayml.com") or host.endswith(".runwayml.cloud")):
                logging.getLogger(__name__).warning("Comet output CDN hostname: %r", host)
                raise ValueError("Unverified output host; task receipt retained")
            data = bytearray()
            with client.stream("GET", url, follow_redirects=False) as response:
                response.raise_for_status()
                for chunk in response.iter_bytes():
                    data.extend(chunk)
                    if len(data) > MAX_BYTES:
                        raise ValueError("Audio too large")
            if not (data.startswith(b"ID3") or (len(data) >= 2 and data[0] == 255 and data[1] & 224 == 224)):
                raise ValueError("Expected MP3")
            temp = audio.with_suffix(".tmp")
            temp.write_bytes(data)
            temp.replace(audio)
            if validate_audio is not None:
                validate_audio(audio)
            return audio
        time.sleep(3)
    raise TimeoutError("Task retained; confirm resumes without new submission")
