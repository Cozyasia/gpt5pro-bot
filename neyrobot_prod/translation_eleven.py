"""Paid narration adapter; call only inside a confirmed translation reservation."""
import hashlib
import json
import time
from pathlib import Path
from urllib.parse import urlsplit
from .voice_catalog import published_voices
from .russian_voice_providers import comet_eleven_submit, comet_eleven_status
from .voice_preview_io import disk_lock, write_json

def narrate(client, key, request_id, voice_id, text, root):
    if voice_id not in {v.voice_id for v in published_voices() if v.model == "eleven_v4"}:
        raise ValueError("Unapproved narration voice")
    if not key or not request_id or not text.strip() or len(text) > 1000:
        raise ValueError("Invalid narration request")
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    stem = hashlib.sha256(request_id.encode()).hexdigest()
    fingerprint = hashlib.sha256(json.dumps([voice_id, text], ensure_ascii=False).encode()).hexdigest()
    receipt = root / (stem + ".json")
    with disk_lock(root / (stem + ".lock")):
        if receipt.exists():
            record = json.loads(receipt.read_text())
            if record["fingerprint"] != fingerprint or not record["id"]:
                raise RuntimeError("Narration submission requires reconciliation")
        else:
            record = {"fingerprint": fingerprint, "id": None}
            write_json(receipt, record)
            record["id"] = comet_eleven_submit(client, key, voice_id, text)
            write_json(receipt, record)
        for _ in range(40):
            metadata = {}
            url = comet_eleven_status(client, key, record["id"], metadata=metadata)
            if metadata:
                record.update(metadata)
                write_json(receipt, record)
            if not url:
                time.sleep(3)
                continue
            parsed = urlsplit(url)
            host = parsed.hostname or ""
            if parsed.scheme != "https" or parsed.username or parsed.password or parsed.port not in (None, 443) or not (host in ("runwayml.com", "dnznrvs05pmza.cloudfront.net") or host.endswith(".runwayml.com") or host.endswith(".runwayml.cloud")):
                raise ValueError("Unverified narration output host")
            data = bytearray()
            with client.stream("GET", url, follow_redirects=False) as response:
                response.raise_for_status()
                for chunk in response.iter_bytes():
                    data.extend(chunk)
                    if len(data) > 8 * 1024 * 1024:
                        raise ValueError("Narration too large")
            if not (data.startswith(b"ID3") or (len(data) >= 2 and data[0] == 255 and data[1] & 224 == 224)):
                raise ValueError("Expected MP3 narration")
            return bytes(data)
        raise TimeoutError("Narration task retained for reconciliation")
