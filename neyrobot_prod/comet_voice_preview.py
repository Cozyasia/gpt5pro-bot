import json
import logging
import time
from pathlib import Path
from urllib.parse import urlsplit
from .voice_catalog import Voice, preview_key
from .voice_quality_test import SAMPLE, INSTRUCTIONS
from .russian_voice_providers import comet_eleven_submit, comet_eleven_status

MAX_BYTES = 8 * 1024 * 1024

def prepare_comet_preview(directory, client, key, voice_id, *, confirm=False):
    root = Path(directory)
    root.mkdir(parents=True, exist_ok=True)
    voice = Voice("comet", "eleven_v4", voice_id, voice_id)
    stem = preview_key(voice, SAMPLE, INSTRUCTIONS)
    audio = root / (stem + ".mp3")
    receipt = root / (stem + ".task.json")
    if audio.is_file() and 0 < audio.stat().st_size <= MAX_BYTES:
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
        with receipt.open("x") as handle:
            json.dump({"id": None}, handle)
        task = comet_eleven_submit(client, key, voice_id, SAMPLE)
        receipt.write_text(json.dumps({"id": task}))
    for _ in range(20):
        url = comet_eleven_status(client, key, task)
        if url:
            host = urlsplit(url).hostname or ""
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
            return audio
        time.sleep(3)
    raise TimeoutError("Task retained; confirm resumes without new submission")
