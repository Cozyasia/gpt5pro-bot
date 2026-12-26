"""HeyGen video-to-audio lip synchronization for prepared scene intervals."""
import asyncio
import hashlib
import os
import subprocess
import tempfile
from urllib.parse import urlparse

import httpx

API = "https://api.heygen.com/v3/lipsyncs"


def attach_scene_audio(video_path, audio_bytes, output_path, duration_s, *, ffmpeg="ffmpeg"):
    """Include the original driver audio in the input video as required by HeyGen."""
    if not audio_bytes or duration_s <= 0:
        raise ValueError("Missing scene audio or invalid duration")
    with tempfile.TemporaryDirectory() as tmp:
        audio_path = os.path.join(tmp, "driver.mp3")
        with open(audio_path, "wb") as audio_file:
            audio_file.write(audio_bytes)
        result = subprocess.run([
            ffmpeg, "-v", "error", "-y", "-i", str(video_path), "-i", audio_path,
            "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac",
            "-b:a", "128k", "-t", f"{duration_s:.3f}", "-movflags", "+faststart",
            str(output_path),
        ], capture_output=True, timeout=120)
        if result.returncode or not os.path.isfile(output_path) or os.path.getsize(output_path) < 512:
            raise RuntimeError("Could not attach the original audio to the HeyGen scene")
    return str(output_path)


def _https(url):
    parsed = urlparse(str(url or ""))
    return parsed.scheme == "https" and bool(parsed.hostname) and not parsed.username


def _data(response):
    try:
        body = response.json()
    except ValueError:
        raise RuntimeError(f"HeyGen Lipsync: HTTP {response.status_code}, invalid response") from None
    if response.is_error:
        error = body.get("error") or {} if isinstance(body, dict) else {}
        code = error.get("code", "") if isinstance(error, dict) else ""
        raise RuntimeError(f"HeyGen Lipsync: HTTP {response.status_code} {str(code)[:80]}")
    if not isinstance(body, dict):
        raise RuntimeError("HeyGen Lipsync: invalid response")
    data = body.get("data", body)
    if not isinstance(data, dict):
        raise RuntimeError("HeyGen Lipsync: invalid response data")
    return data


async def run_heygen_lipsync(video_url, audio_url, *, api_key, request_key,
                             existing_task_id="", on_task_id=None, max_wait_s=1800,
                             transport=None):
    """Submit once or resume a known task. Return a signed output URL."""
    if not api_key or not request_key or not _https(video_url) or not _https(audio_url):
        raise ValueError("HeyGen Lipsync requires a key, request ID and HTTPS inputs")
    headers = {"X-Api-Key": api_key}
    async with httpx.AsyncClient(timeout=90, follow_redirects=False, transport=transport) as client:
        task_id = str(existing_task_id or "").strip()
        if not task_id:
            idem = "neyronix-" + hashlib.sha256(str(request_key).encode()).hexdigest()
            response = await client.post(API, headers={**headers, "Idempotency-Key": idem}, json={
                "video": {"type": "url", "url": video_url},
                "audio": {"type": "url", "url": audio_url},
                "mode": "precision", "title": "NEYRONIX vocal scene",
                "keep_the_same_format": True, "enable_dynamic_duration": False,
                "enable_speech_enhancement": False, "disable_music_track": False,
            })
            task_id = str(_data(response).get("lipsync_id") or "")
            if not task_id:
                raise RuntimeError("HeyGen Lipsync: missing task ID; submission may have been accepted")
            if callable(on_task_id):
                on_task_id(task_id)
        if not all(c.isalnum() or c in "_-" for c in task_id):
            raise ValueError("Invalid HeyGen task ID")
        loop = asyncio.get_running_loop()
        deadline = loop.time() + max(1, max_wait_s)
        while True:
            data = _data(await client.get(API + "/" + task_id, headers=headers))
            status = str(data.get("status") or "").lower()
            if status in ("completed", "complete", "success", "succeeded"):
                url = data.get("video_url")
                if not _https(url):
                    raise RuntimeError("HeyGen Lipsync: missing HTTPS output")
                return str(url)
            if status in ("failed", "error", "cancelled", "canceled"):
                raise RuntimeError("HeyGen Lipsync failed: " + str(data.get("failure_code") or status)[:100])
            if loop.time() >= deadline:
                raise TimeoutError("HeyGen Lipsync is still processing; resume using the saved task ID")
            await asyncio.sleep(min(10, max(0, deadline - loop.time())))
