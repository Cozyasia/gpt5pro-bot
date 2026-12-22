"""Shot-list mode for vocal music videos longer than 10 seconds.

The original ScenePlan is one continuous take: every scene starts from the
last frame of the previous one and "teleportation" is forbidden, so a 30 s
clip became a single walk. A music video needs cuts. This module:

* splits the clip into shots of 5 s (or 10 s for long clips) in code, so the
  timeline always validates;
* asks the language model only for the content of each shot: performance
  (singing to camera) or story, location, wardrobe, camera, action;
* guarantees singing shots where vocals are, and returns the same strict
  ScenePlan JSON the rest of the pipeline already validates and renders;
* marks every shot action with a "SHOT n |" prefix so the renderer knows to
  start each shot from its own keyframe (a hard cut) instead of continuing.
"""
from __future__ import annotations

import json
import math
import os
import re
from typing import Optional

MIN_DURATION_S = 11          # 10 s and shorter clips stay a single shot
SHOT_PREFIX = "SHOT "
TYPES = ("performance", "story")


def shots_enabled(env: Optional[dict] = None) -> bool:
    source = os.environ if env is None else env
    return str(source.get("MUSIC_VIDEO_SHOT_LIST", "1")).strip().lower() not in ("0", "false", "no", "off")


TARGET_SCENE_S = 8  # one location block; cuts inside it come from edit_plan (inserts, second angle)


def shot_lengths(duration_s: int, max_shots: int) -> list[int]:
    """Scene (location block) lengths of about 8 s, whole seconds, at most 10 s each.

    8 s blocks leave room to move every boundary onto a sung phrase (edit_plan.retime_bounds):
    6 blocks of exactly 10 s for 60 s left none, so cuts fell on a timer.
    """
    duration = int(duration_s)
    if duration <= 10:
        return [duration]
    count = max(math.ceil(duration / TARGET_SCENE_S), math.ceil(duration / 10))
    if count > max_shots:
        raise ValueError(f"{duration} s needs more than {max_shots} shots")
    base, rest = divmod(duration, count)
    return [base + 1] * rest + [base] * (count - rest)


def timeline(duration_s: int, max_shots: int) -> list[tuple[float, float]]:
    out, cursor = [], 0.0
    for length in shot_lengths(duration_s, max_shots):
        out.append((cursor, cursor + length))
        cursor += length
    return out


SAME_WARDROBE = "same as reference"
SINGLE_TAKE = ("ONE continuous take in this ONE location from the first to the last frame: no cut, no transition, "
               "no morphing or dissolving into another place; the background stays the same place.")
FIRST_SHOT_FACE = "The singer faces the camera, face fully visible and lit (never from behind)."


def build_request(*, music_brief: str, video_brief: str, duration_s: int,
                  spans: list[tuple[float, float]], vocal_start_s: Optional[float]) -> str:
    shot_lines = "\n".join(f"  shot {i}: {a:g}-{b:g} s" for i, (a, b) in enumerate(spans, start=1))
    return (
        "You are the director of a music video. Write a SHOT LIST for the fixed timeline below. "
        "The lead Character Identity Pack person is the singer and appears in every shot with the same face and age. "
        "Hard cuts between shots are expected: shots may change location, time of day and situation, include memories "
        "or flashbacks, and show the story of the song, as long as everything follows the user's briefs and the song's "
        "meaning. Do not add other named people, brands or text on screen. "
        "Two shot types: 'performance' = the singer sings to camera, medium close-up (chest up), face fully visible; "
        "'story' = cinematic action with camera and body movement; the singer does NOT sing (lips closed). "
        "Every shot is a location block that the editor cuts on the song's phrases: give each shot a 'cutaway' = "
        "a second, short beat in the SAME location seen medium or wide (a gesture, a walk, a look, a detail of the "
        "place), lips closed; for a story shot the cutaway is a second camera angle of the same moment. "
        "For every shot set face: 'visible' when the face is seen frontally, three-quarter or in profile, "
        "'hidden' when the singer is seen from behind, silhouetted or too far to see the mouth. "
        "Shot 1 is the reference frame the user approves: it must show the singer's face (face: 'visible'), "
        "never a back view or silhouette. "
        "Alternate types; use performance where vocals are strong; open with a story shot when vocals start later. "
        "Write location, wardrobe, camera, action, start_state and end_state in English, short and concrete. "
        "start_state and end_state of a shot are in the SAME location (a hard cut, not the shot, changes the place); "
        "one action and one simple camera move per shot. "
        "You cannot see the reference photos, so never describe the outfit yourself: set wardrobe to exactly "
        "'same as reference' in every shot. Only if the VIDEO BRIEF explicitly asks for other clothing, write that "
        "clothing in the shots it applies to.\n"
        f"Duration: {int(duration_s)} s. Vocal start: {vocal_start_s if vocal_start_s is not None else 'unknown'} s.\n"
        f"Timeline (fixed, do not change):\n{shot_lines}\n"
        'Return ONE JSON object: {"shots": [{"shot": 1, "type": "performance|story", "face": "visible|hidden", "location": "...", '
        '"wardrobe": "...", "camera": "...", "action": "...", "cutaway": "...", "start_state": "...", "end_state": "..."}]} '
        f"with exactly {len(spans)} shots.\n\n"
        f"MUSIC BRIEF:\n{(music_brief or '').strip()[:1500]}\n\nVIDEO BRIEF:\n{(video_brief or '').strip()[:2500]}"
    )


def _text(value, limit=400) -> str:
    return " ".join(str(value or "").split())[:limit]


def parse_shots(raw: str, count: int) -> list[dict]:
    match = re.search(r"\{.*\}", str(raw or ""), re.S)
    if not match:
        raise ValueError("no JSON object in shot list")
    shots = json.loads(match.group(0)).get("shots")
    if not isinstance(shots, list) or len(shots) != count:
        raise ValueError(f"shot list must contain exactly {count} shots")
    out = []
    for i, shot in enumerate(shots, start=1):
        if not isinstance(shot, dict):
            raise ValueError("each shot must be an object")
        kind = _text(shot.get("type"), 20).lower()
        face = _text(shot.get("face"), 20).lower()
        item = {
            "type": kind if kind in TYPES else "story",
            "face": "hidden" if face == "hidden" else "visible",
            "location": _text(shot.get("location"), 200),
            "wardrobe": _text(shot.get("wardrobe"), 200) or SAME_WARDROBE,
            "camera": _text(shot.get("camera"), 200),
            "action": _text(shot.get("action"), 400),
            "cutaway": _text(shot.get("cutaway"), 240),
            "start_state": _text(shot.get("start_state"), 300),
            "end_state": _text(shot.get("end_state"), 300),
        }
        if not item["location"] or not item["action"]:
            raise ValueError(f"shot {i} needs a location and an action")
        out.append(item)
    # Shot 1 is the keyframe the user approves; a back-to-camera opening (seen on
    # staging) left nothing to check. Its face is always visible.
    if out[0]["face"] != "visible":
        out[0]["face"] = "visible"
        out[0]["action"] = (FIRST_SHOT_FACE + " " + out[0]["action"])[:400]
    return out


def assign_performance(shots: list[dict], spans: list[tuple[float, float]], vocal_start_s: Optional[float],
                       require_lip_sync: bool) -> list[dict]:
    """Only shots with vocals can be performance shots; a vocal clip gets at least one per two shots."""
    start = 0.0 if vocal_start_s is None else float(vocal_start_s)
    voiced = [b - max(a, start) >= 2.0 for a, b in spans]
    for shot, has_voice in zip(shots, voiced):
        if shot["type"] == "performance" and not has_voice:
            shot["type"] = "story"
    if require_lip_sync:
        candidates = [i for i, ok in enumerate(voiced) if ok]
        wanted = max(1, len(candidates) // 2)
        have = [i for i in candidates if shots[i]["type"] == "performance"]
        for i in candidates[::2]:
            if len(have) >= wanted:
                break
            if i not in have:
                shots[i]["type"] = "performance"
                have.append(i)
    return shots


def action_line(index: int, shot: dict) -> str:
    return (f"{SHOT_PREFIX}{index} | TYPE: {shot['type']} | FACE: {shot.get('face', 'visible')} | LOCATION: {shot['location']} | "
            f"CAMERA: {shot['camera'] or 'steady'} | ACTION: {shot['action']}"
            + (f" | CUTAWAY: {shot['cutaway']}" if shot.get("cutaway") else ""))


DEFAULT_CUTAWAY = ("a medium-wide view of the singer in the same place: a slow walk or a look into the distance, "
                   "lips closed")


def cutaway_of(contract) -> str:
    """The shot director's cutaway beat for this location, or a neutral default."""
    action = str(getattr(contract, "action", "") or "")
    if " | CUTAWAY: " in action:
        return action.split(" | CUTAWAY: ", 1)[1].strip() or DEFAULT_CUTAWAY
    return DEFAULT_CUTAWAY


def location_of(contract) -> str:
    for item in getattr(contract, "world_state", ()) or ():
        if str(item).startswith("LOCATION: "):
            return str(item)[len("LOCATION: "):]
    return "the same location"


def cutaway_render_prompt(contract, index: int, role: str, second_angle: bool) -> str:
    """Keyframe/video direction for the insert (or the second story angle) of a location block."""
    beat = "SECOND CAMERA ANGLE of the same moment" if second_angle else "CUTAWAY"
    return (
        f"MUSIC VIDEO — SHOT {index} {beat}. Same location as the shot: {location_of(contract)}. "
        f"ACTION: {cutaway_of(contract)}. FRAMING: medium or wide, a different camera angle from the main shot; "
        "the singer is NOT singing: lips closed, no talking. "
        f"WORLD: {' | '.join(getattr(contract, 'world_state', ()) or ())}. ROLE: {role}. "
        "IDENTITY: keep the exact face, young age, face fullness, soft jawline, smooth skin, skin tone, hairline and "
        f"outfit of FACE_FRONT / BODY_FULL. {SINGLE_TAKE} "
        "Photorealistic, cinematic music-video look; no text, no subtitles, no captions, no logos, no watermark. "
        "ONE single full-frame VERTICAL 9:16 image; never a collage, split screen, panels, borders or letterbox."
    )


def plan_payload(shots: list[dict], spans: list[tuple[float, float]], *, duration_s: int, aspect: str,
                 vocal_start_s: Optional[float]) -> dict:
    """The strict ScenePlan JSON (validated afterwards by scene_plan_from_dict)."""
    start = 0.0 if vocal_start_s is None else float(vocal_start_s)
    scenes, done = [], []
    for i, (shot, (a, b)) in enumerate(zip(shots, spans), start=1):
        lip_start = lip_end = None
        # Only performance close-ups sing (avatar). Story shots keep the mouth closed: lip-sync on a
        # small, moving face gave a frozen open mouth on staging (22.12, shot 4).
        if shot["type"] == "performance":
            lip_start, lip_end = max(a, start), b
            if lip_end - lip_start < 2.0:
                lip_start = lip_end = None
        world = [f"LOCATION: {shot['location']}"]
        if shot["wardrobe"]:
            world.append(f"WARDROBE: {shot['wardrobe']}")
        scenes.append({
            "index": i, "start_s": a, "end_s": b,
            "action": action_line(i, shot),
            "start_state": shot["start_state"] or f"opening frame of shot {i} at {shot['location']}",
            "end_state": shot["end_state"] or f"closing frame of shot {i}",
            "world_state": world,
            "completed_actions": list(done),
            "future_count": len(spans) - i,
            "lip_sync_start_s": lip_start, "lip_sync_end_s": lip_end,
        })
        done.append(f"shot {i}: {shot['action'][:120]}")
    return {"duration_s": int(duration_s), "aspect": aspect, "vocal_start_s": vocal_start_s, "scenes": scenes}


def is_shot_plan(plan) -> bool:
    scenes = getattr(plan, "scenes", None) or ()
    return bool(scenes) and len(scenes) > 1 and all(str(s.action).startswith(SHOT_PREFIX) for s in scenes)


def shot_render_prompt(contract, index: int, count: int, role: str) -> str:
    """Per-shot direction for keyframe and video. Replaces the continuous-take locks."""
    performance = "TYPE: performance" in contract.action
    if performance:
        framing = "FRAMING: medium close-up, chest up, the singer faces the camera, face and mouth clearly visible and lit."
    else:
        framing = ("FRAMING: cinematic story shot (medium or wide); real body and camera movement; "
                   "the singer is NOT singing: lips closed, no talking.")
    return (
        f"MUSIC VIDEO — SHOT {index}/{count}. A hard cut precedes this shot: it is a NEW composition, not a "
        "continuation of the previous frame. "
        f"{contract.action}. START: {contract.start_state}. END: {contract.end_state}. "
        f"WORLD: {' | '.join(contract.world_state)}. {framing} "
        f"ROLE: {role}. IDENTITY: FACE_FRONT=frontal face, FACE_3Q=turned-face geometry, BODY_FULL=body; "
        "keep the exact face, young age, face fullness, soft jawline, smooth skin, skin tone and hairline of "
        "FACE_FRONT in every shot; relaxed face, lips closed in the still frame, bright soft light on the face. "
        f"{SINGLE_TAKE} "
        "Photorealistic, cinematic music-video look; no text, no subtitles, no captions, no logos, no watermark, "
        "no extra limbs, no duplicates. "
        "ONE single full-frame VERTICAL 9:16 image (portrait orientation); never a collage, split screen, "
        "triptych, panels, borders or letterbox."
    )


def fit_image_to_aspect(image_bytes: bytes, aspect: str = "9:16", max_side: int = 1536) -> bytes:
    """Center-crop a keyframe to the clip aspect. A landscape keyframe made Kling render 16:9 video
    that the assembler padded with blurred copies (seen in a 30 s staging clip)."""
    from io import BytesIO
    from PIL import Image

    w_ratio, h_ratio = (float(x) for x in str(aspect or "9:16").split(":"))
    target = w_ratio / h_ratio
    with Image.open(BytesIO(image_bytes)) as img:
        img = img.convert("RGB")
        width, height = img.size
        current = width / height
        if abs(current - target) < 0.01:
            out = img
        elif current > target:  # too wide: cut the sides
            new_w = int(round(height * target))
            left = (width - new_w) // 2
            out = img.crop((left, 0, left + new_w, height))
        else:  # too tall: cut top and bottom, keep the upper part where faces usually are
            new_h = int(round(width / target))
            top = max(0, (height - new_h) // 3)
            out = img.crop((0, top, width, top + new_h))
        if max(out.size) > max_side:
            scale = max_side / max(out.size)
            out = out.resize((int(out.size[0] * scale), int(out.size[1] * scale)), Image.LANCZOS)
        buf = BytesIO()
        out.save(buf, format="JPEG", quality=92)
        return buf.getvalue()


def is_performance(contract) -> bool:
    """Close-up singing shot (avatar). Non-shot plans: any lip-sync scene counts as performance."""
    action = str(getattr(contract, "action", ""))
    if action.startswith(SHOT_PREFIX):
        return "TYPE: performance" in action
    return bool(getattr(contract, "has_lip_sync", False))
