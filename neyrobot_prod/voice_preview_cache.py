"""Offline-friendly preview generation. Caller supplies authorized provider transport."""
from pathlib import Path
from tempfile import NamedTemporaryFile
from .voice_catalog import preview_key

MAX_AUDIO_BYTES = 8 * 1024 * 1024

def prepare_previews(voices, text, instructions, directory, synthesize, *, max_requests=0):
    if not isinstance(max_requests, int) or not 0 <= max_requests <= 13:
        raise ValueError("Invalid request budget")
    root = Path(directory)
    root.mkdir(parents=True, exist_ok=True)
    results = {}
    remaining = max_requests
    for voice in voices:
        key = preview_key(voice, text, instructions)
        path = root / (key + ".mp3")
        if path.is_file() and 0 < path.stat().st_size <= MAX_AUDIO_BYTES:
            results[voice.voice_id] = path
            continue
        if remaining == 0:
            continue
        remaining -= 1
        audio = synthesize(voice, text, instructions)
        if not isinstance(audio, bytes) or not 0 < len(audio) <= MAX_AUDIO_BYTES:
            raise ValueError("Invalid preview audio")
        if not (audio.startswith(b"ID3") or (len(audio) >= 2 and audio[0] == 255 and audio[1] & 224 == 224)):
            raise ValueError("Expected MP3 audio")
        temporary = None
        try:
            with NamedTemporaryFile(dir=root, delete=False) as handle:
                temporary = Path(handle.name)
                handle.write(audio)
            temporary.replace(path)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        results[voice.voice_id] = path
    return results
