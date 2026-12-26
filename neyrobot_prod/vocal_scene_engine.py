"""Kling 3.0 engine for vocal-clip base scenes.

Seedance 2.5 refuses reference frames that show a realistic human face, so a
clip built around a person's portrait cannot use it reliably. This module makes
the base (mute) scene footage with Kling 3.0 image-to-video through CometAPI.

Billing rules kept here:
* one create request per scene, never retried automatically;
* a provider task id is reported through ``on_task_id`` and, when one is
  already known (restart), the task is only polled, never re-created;
* the wallet charge stays in the caller (charge only after delivery).

Comet accepts Kling durations of 5 or 10 seconds, so a shorter scene is
generated at the next allowed length and trimmed locally to its exact length.
"""
from __future__ import annotations

import os
import subprocess
from typing import Awaitable, Callable, Optional

DEFAULT_ENGINE = "avatar"  # staging A/B test; Render has no room for VOCAL_SCENE_ENGINE (300-var limit)
KLING_V3_MODEL = "kling-v3"
ALLOWED_SECONDS = (5, 10)


def vocal_scene_engine(env: Optional[dict] = None) -> str:
    """'kling' (default), 'avatar' (Kling Avatar, audio-driven) or 'seedance', from VOCAL_SCENE_ENGINE."""
    source = os.environ if env is None else env
    value = str(source.get("VOCAL_SCENE_ENGINE", DEFAULT_ENGINE) or DEFAULT_ENGINE).strip().lower()
    return value if value in ("kling", "avatar", "seedance") else DEFAULT_ENGINE


def kling_scene_mode(env: Optional[dict] = None) -> str:
    source = os.environ if env is None else env
    value = str(source.get("VOCAL_SCENE_KLING_MODE", "pro") or "pro").strip().lower()
    return value if value in ("std", "pro") else "pro"


def kling_billed_seconds(scene_seconds: float) -> int:
    seconds = float(scene_seconds)
    if seconds <= 0:
        raise ValueError("scene duration must be positive")
    for allowed in ALLOWED_SECONDS:
        if seconds <= allowed + 1e-6:
            return allowed
    raise ValueError(f"Kling scene longer than {ALLOWED_SECONDS[-1]} s is not supported: {seconds}")


# Staging 22.12: an avatar shot carried burned-in pseudo-subtitles, a Kling shot morphed one room into another.
NEGATIVE_PROMPT = ("text, subtitles, captions, letters, words, watermark, logo, signage text, scene transition, "
                   "morphing, dissolve, location change, split screen, extra people")
NO_TEXT = "No text of any kind in the frame: no subtitles, captions, lyrics, letters, logos or watermarks."


def kling_v3_payload(*, image_url: str, prompt: str, scene_seconds: float, aspect: str, mode: str) -> dict:
    if not str(image_url or "").startswith("https://"):
        raise ValueError("Kling needs an HTTPS image URL")
    text = str(prompt or "").strip()
    if not text:
        raise ValueError("empty Kling prompt")
    if len(text) > 2480:  # provider limit is 2500 characters
        text = text[:2476].rstrip() + "..."
    return {
        "image": image_url,
        "prompt": text,
        "model_name": KLING_V3_MODEL,
        "mode": mode if mode in ("std", "pro") else "pro",
        "duration": str(kling_billed_seconds(scene_seconds)),
        "aspect_ratio": aspect or "9:16",
        "sound": "off",  # the song is muxed later; lip-sync runs on mute footage
        "negative_prompt": NEGATIVE_PROMPT,
    }


def trim_video_file(src: str, dst: str, seconds: float, ffmpeg: str = "ffmpeg") -> str:
    """Cut ``src`` to exactly ``seconds`` (re-encoded so the cut is frame accurate)."""
    cmd = [
        ffmpeg, "-y", "-v", "error", "-i", src, "-t", f"{float(seconds):.3f}",
        "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", dst,
    ]
    subprocess.run(cmd, check=True, capture_output=True, timeout=300)
    return dst


CreateAndPoll = Callable[..., Awaitable[object]]
PollOnly = Callable[[str], Awaitable[object]]


async def generate_kling_scene(
    *,
    create_and_poll: CreateAndPoll,
    poll_existing: PollOnly,
    create_path: str,
    image_url: str,
    prompt: str,
    scene_seconds: float,
    aspect: str,
    mode: str,
    existing_task_id: str = "",
    on_task_id: Optional[Callable[[str], None]] = None,
):
    """Return the provider result (bytes or a file path) for one base scene."""
    task_id = str(existing_task_id or "").strip()
    if task_id:
        return await poll_existing(task_id)
    payload = kling_v3_payload(
        image_url=image_url, prompt=prompt, scene_seconds=scene_seconds, aspect=aspect, mode=mode,
    )
    return await create_and_poll([(create_path, payload)], on_task_id=on_task_id)


def engine_label(env: Optional[dict] = None) -> str:
    """Name shown to the user for the engine that renders the base scenes."""
    return {"kling": "Kling 3.0", "avatar": "Kling Avatar"}.get(vocal_scene_engine(env), "Seedance 2.5")


def track_label(is_custom_track: bool) -> str:
    """How the soundtrack is named in status messages."""
    return "ваш загруженный трек" if is_custom_track else "исходный трек Suno"


PERFORMANCE_FRAMING = (
    " LIP-SYNC FRAMING (mandatory for this scene): the singer faces the camera, frontal or a slight three-quarter "
    "angle, the whole face and mouth clearly visible and in focus for the entire shot; head steady with only small "
    "natural movements; never look down, never turn away, never cover the mouth; soft frontal key light on the face, "
    "no deep shadows; camera slow and steady (gentle push-in or static), no fast pans; lips relaxed and closed, "
    "ready for singing to be added later. Keep the exact face, age, skin tone and hairline of FACE_FRONT."
)


STORY_FRAMING = (
    "STORY SHOT: the singer is not singing, lips closed; one continuous take in one location, no transition "
    "to another place; keep the exact face and age of FACE_FRONT."
)


def kling_scene_prompt(base_prompt: str, has_lip_sync: bool, mood_text: str = "", story_singing: bool = False) -> str:
    """Kling follows 'narrative, not performance' literally and turns the face away;
    lip-sync needs a visible frontal face, so lip-sync scenes get explicit framing.
    The song's mood (music_mood.scene_lines) goes first too, so it survives the trim."""
    text = str(base_prompt or "").strip()
    head = []
    if story_singing:  # legacy name: a story shot (never sings since 22.12)
        head.append(STORY_FRAMING)
    elif has_lip_sync:
        head.append(PERFORMANCE_FRAMING.strip())
    if mood_text:
        head.append(" ".join(str(mood_text).split())[:400])
    return (" ".join(head) + " " + text).strip() if head else text


AVATAR_PROMPT = (
    "The singer performs the song to camera: accurate lip sync to the vocal, natural breathing, "
    "mouth closed during instrumental pauses. Keep the exact face, age, skin tone, hairline, wardrobe "
    "and background of the reference image. Steady medium close-up, the camera does not pull back. Hands "
    "relaxed or small natural gestures; no held pose or ritual gesture while singing. " + NO_TEXT
)

# Avatar models smile by default; a serious ballad then looks absurd. Restrained is the safe default.
DEFAULT_MOOD = (
    "EMOTION: serious, restrained and soulful; sincere, slightly melancholic gaze; calm eyes, small natural "
    "eyebrow movement; no smiling, no grinning, no laughing, no squinting from a smile."
)
JOY_WORDS = ("весел", "радост", "счаст", "улыб", "смех", "праздн", "танц", "joy", "happy", "smil", "fun", "party", "celebrat")


AVATAR_PROMPT_LIMIT = 700  # long Russian prompts coincided with Comet 500 "parse_response_failed"


def avatar_prompt(user_description: str = "", scene_action: str = "", mood_text: str = "") -> str:
    """Short English avatar direction: singing, the song's mood (music_mood.avatar_lines) and a
    brief action. The user's (Russian) description is not sent: the mood already carries it."""
    action = " ".join(str(scene_action or "").split())
    # Only the shot's own ACTION: the rest of the line (MOOD, CUTAWAY) belongs to other takes. On staging
    # (23.12) the cutaway's gesture reached the avatar, which held it while singing and pulled back.
    action = action.split("ACTION:", 1)[-1].split(" | ", 1)[0].strip()[:200] if action else ""
    if mood_text:
        mood = " ".join(str(mood_text).split())[:300]
    else:
        description = str(user_description or "").lower()
        joyful = any(word in description for word in JOY_WORDS)
        mood = ("EMOTION: joyful; smiles are allowed when they fit the words."
                if joyful else "EMOTION: serious, restrained; no smiling, no grinning, no laughing.")
    parts = [AVATAR_PROMPT, mood]
    if action:
        parts.append(f"SCENE: {action}")
    return " ".join(parts)[:AVATAR_PROMPT_LIMIT]


def avatar_mode(env: Optional[dict] = None) -> str:
    source = os.environ if env is None else env
    value = str(source.get("VOCAL_SCENE_AVATAR_MODE", "pro") or "pro").strip().lower()
    return value if value in ("std", "pro") else "pro"


def avatar_payload(*, image: str, sound_url: str, prompt: str, mode: str) -> dict:
    """Image must be a public HTTPS URL: a ~2 MB base64 body made Comet's upstream
    answer with an HTML error page (500 parse_response_failed)."""
    if not str(image or "").startswith("https://"):
        raise ValueError("Kling Avatar needs an HTTPS image URL")
    if not str(sound_url or "").startswith("https://"):
        raise ValueError("Kling Avatar needs an HTTPS audio URL")
    text = (str(prompt or "").strip() or avatar_prompt())[:AVATAR_PROMPT_LIMIT]
    return {"image": image, "prompt": text, "mode": mode if mode in ("std", "pro") else "pro",
            "sound_file": sound_url}


async def generate_avatar_scene(*, create_and_poll: CreateAndPoll, poll_existing: PollOnly, create_path: str,
                                image_url: str, sound_url: str, prompt: str, mode: str,
                                existing_task_id: str = "", on_task_id=None):
    """One audio-driven singing scene: one create request, a known task is only polled."""
    task_id = str(existing_task_id or "").strip()
    if task_id:
        return await poll_existing(task_id)
    payload = avatar_payload(image=image_url, sound_url=sound_url, prompt=prompt, mode=mode)
    return await create_and_poll([(create_path, payload)], on_task_id=on_task_id)
