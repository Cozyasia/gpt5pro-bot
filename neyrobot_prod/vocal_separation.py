"""Vocal stem for the lip-sync driver (CometAPI Suno: upload clip + gen_stem).

The mixed soundtrack makes avatar / lip-sync mouths chew on drums and synths.
This module asks Suno to split the clip's trimmed audio and returns the vocal
stem, which is used ONLY to drive mouths; the final clip keeps the original mix.

Money rules: every create request (upload, gen_stem) is sent at most once per
clip. Task ids are reported through ``on_task`` so a restarted job polls the
existing task instead of paying again. Any failure returns None and the caller
keeps the mixed audio, so separation can never fail a paid clip.
"""
from __future__ import annotations

import asyncio
import time

UPLOAD_PATH = "/suno/uploads/audio-url"
SUBMIT_PATH = "/suno/submit/music"
FETCH_PATH = "/suno/fetch/{id}"
UPLOAD_WAIT_S = 240
STEM_WAIT_S = 480
POLL_EVERY_S = 6
MAX_DURATION_DRIFT_S = 0.6
FAILED = {"failed", "fail", "error", "canceled", "cancelled", "rejected", "failure"}


def _clips(payload) -> list[dict]:
    """All clip-like dicts (have an id and audio_url or title) anywhere in a reply."""
    found: list[dict] = []

    def walk(value):
        if isinstance(value, dict):
            if value.get("id") and ("audio_url" in value or "title" in value or "model_name" in value):
                found.append(value)
            for child in value.values():
                walk(child)
        elif isinstance(value, list):
            for child in value:
                walk(child)

    walk(payload)
    return found


def task_id_from(payload) -> str:
    """Comet replies either {"data": "<id>"} or {"id": ...} / {"data": {"task_id": ...}}."""
    if not isinstance(payload, dict):
        return ""
    data = payload.get("data")
    if isinstance(data, str) and data.strip():
        return data.strip()
    for source in (data if isinstance(data, dict) else {}, payload):
        for key in ("task_id", "id"):
            value = source.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return ""


def task_status(payload) -> str:
    if not isinstance(payload, dict):
        return ""
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    return str(data.get("status") or payload.get("status") or "").lower()


def uploaded_clip_id(payload) -> str:
    for clip in _clips(payload):
        if str(clip.get("status") or "").lower() not in FAILED:
            return str(clip["id"])
    return ""


def _is_vocal_stem(clip: dict) -> bool:
    meta = clip.get("metadata") if isinstance(clip.get("metadata"), dict) else {}
    label = str(meta.get("stem_type_group_name") or clip.get("stem_type_group_name") or "")
    if not label:
        # Comet titles stems "<song title> (Vocals)": only the suffix names the stem.
        title = str(clip.get("title") or "")
        label = title[title.rfind("(") + 1:].rstrip(")") if title.endswith(")") and "(" in title else ""
    label = label.strip().lower()
    return "vocal" in label and "backing" not in label and "instrumental" not in label


def vocal_stem_url(payload) -> str:
    """Audio URL of the lead-vocal stem once it is ready, else ''."""
    for clip in _clips(payload):
        url = str(clip.get("audio_url") or "")
        if _is_vocal_stem(clip) and url.startswith("http"):
            if str(clip.get("status") or "complete").lower() in ("complete", "completed", "succeeded", "success", ""):
                return url
    return ""


def upload_payload(audio_url: str) -> dict:
    return {"url": audio_url}


def stem_payload(upload_task_id: str, clip_id: str) -> dict:
    """gen_stem request as documented by CometAPI (copy the other fields as-is)."""
    return {
        "task": "gen_stem",
        "task_id": upload_task_id,
        "generation_type": "TEXT",
        "title": "clip stems",
        "mv": "chirp-auk",
        "make_instrumental": True,
        "continue_clip_id": clip_id,
        "continued_aligned_prompt": None,
        "continue_at": None,
        "stem_type_id": 91,
        "stem_type_group_name": "Twelve",
        "stem_task": "twelve",
    }


def duration_matches(source_s: float, stem_s: float) -> bool:
    return source_s > 0 and stem_s > 0 and abs(source_s - stem_s) <= MAX_DURATION_DRIFT_S


def describe(payload, limit: int = 500) -> str:
    """Short, secret-free shape of a reply for logs (statuses and titles, no URLs)."""
    clips = _clips(payload)
    parts = [f"status={task_status(payload) or '?'}", f"clips={len(clips)}"]
    parts += [f"{str(c.get('title') or '')[:40]}:{c.get('status') or '?'}" for c in clips[:14]]
    return " ".join(parts)[:limit]


async def _poll(fetch, task_id: str, ready, wait_s: float, *, sleep=asyncio.sleep, now=time.monotonic):
    started, last = now(), None
    while now() - started < wait_s:
        last = await fetch(task_id)
        value = ready(last)
        if value:
            return value, last
        if task_status(last) in FAILED:
            return "", last
        await sleep(POLL_EVERY_S)
    return "", last


async def separate_vocals(*, post, fetch, audio_url: str, tasks: dict, on_task, log=None,
                          sleep=asyncio.sleep, now=time.monotonic) -> str:
    """Return the vocal stem URL or ''. ``post(path, json)`` and ``fetch(task_id)`` return parsed JSON.

    ``tasks`` holds ids saved by an earlier run of the same clip
    (keys ``upload`` / ``stem``); a saved id is polled, never re-created.
    """
    stem_task = tasks.get("stem") or ""
    if not stem_task:
        upload_task = tasks.get("upload") or ""
        if not upload_task:
            reply = await post(UPLOAD_PATH, upload_payload(audio_url))
            upload_task = task_id_from(reply)
            if not upload_task:
                if log: log.warning("vocal separation: upload gave no task id: %s", describe(reply))
                return ""
            on_task("upload", upload_task)
        clip_id, reply = await _poll(fetch, upload_task, uploaded_clip_id, UPLOAD_WAIT_S, sleep=sleep, now=now)
        if not clip_id:
            if log: log.warning("vocal separation: uploaded clip not ready: %s", describe(reply))
            return ""
        reply = await post(SUBMIT_PATH, stem_payload(upload_task, clip_id))
        stem_task = task_id_from(reply)
        if not stem_task:
            if log: log.warning("vocal separation: gen_stem gave no task id: %s", describe(reply))
            return ""
        on_task("stem", stem_task)
    url, reply = await _poll(fetch, stem_task, vocal_stem_url, STEM_WAIT_S, sleep=sleep, now=now)
    if log: log.info("vocal separation result: found=%s %s", bool(url), describe(reply))
    return url
