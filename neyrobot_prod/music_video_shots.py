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
    # CUTAWAY stays last: cutaway_of reads everything after it.
    return (f"{SHOT_PREFIX}{index} | TYPE: {shot['type']} | FACE: {shot.get('face', 'visible')} | LOCATION: {shot['location']} | "
            f"CAMERA: {shot['camera'] or 'steady'} | ACTION: {shot['action']}"
            + (f" | MOOD: {shot['mood']}" if shot.get("mood") else "")
            + (f" | CUTAWAY: {shot['cutaway']}" if shot.get("cutaway") else ""))


CUTAWAY_AT = "CUTAWAY_AT: "  # world_state marker: clip time of the line the insert illustrates
LINE_CUTS = "CUTS: song lines"  # world_state marker: boundaries already sit on the song's lines


def is_line_plan(plan) -> bool:
    """Semantic plan: its cuts were placed on line starts and must not be moved again."""
    return any(LINE_CUTS in (getattr(s, "world_state", ()) or ()) for s in (getattr(plan, "scenes", None) or ()))


def cutaway_at(contract) -> Optional[float]:
    for item in getattr(contract, "world_state", ()) or ():
        if str(item).startswith(CUTAWAY_AT):
            try:
                return float(str(item)[len(CUTAWAY_AT):])
            except ValueError:
                return None
    return None


def mood_of(contract) -> str:
    """The shot's own emotion word (semantic plan), or ''."""
    action = str(getattr(contract, "action", "") or "")
    if " | MOOD: " not in action:
        return ""
    return action.split(" | MOOD: ", 1)[1].split(" | ", 1)[0].split(",", 1)[0].strip().lower()


# A sung shot is the closest of the clip: below this face height / frame height its keyframe is redrawn once.
MIN_SING_FACE = {"9:16": 0.22, "1:1": 0.26, "16:9": 0.30}
CLOSER = (" CLOSER: a true close-up, head and shoulders fill the frame, the face takes about a third of the "
          "frame height; nothing else competes with the face.")


# Below this the mouth is unreadable on a phone (staging: 9-14 % on the memorial walk): the shot is filmed
# without singing, the song goes on as voice-over.
MIN_SING_FACE_HARD = {"9:16": 0.14, "1:1": 0.17, "16:9": 0.20}


def can_sing(share: float, aspect: str = "9:16") -> bool:
    """0 means no face was found: unknown, not small - the shot keeps singing (23.12: a large turned
    face read as 0 and the opening shot lost its singing)."""
    share = float(share)
    return share <= 0 or share >= MIN_SING_FACE_HARD.get(aspect, 0.14)


def needs_closer(share: float, aspect: str = "9:16") -> bool:
    """True when a sung shot's keyframe shows the face too small (0 = no face found: redraw too)."""
    return float(share) < MIN_SING_FACE.get(aspect, 0.22)


def orientation(aspect: str = "9:16") -> str:
    """Image-format sentence for keyframe prompts (the user picks 9:16, 16:9 or 1:1)."""
    if aspect == "16:9":
        return "ONE single full-frame HORIZONTAL 16:9 image (landscape orientation)"
    if aspect == "1:1":
        return "ONE single full-frame SQUARE 1:1 image"
    return "ONE single full-frame VERTICAL 9:16 image (portrait orientation)"


def _world(contract) -> str:
    return " | ".join(str(w) for w in (getattr(contract, "world_state", ()) or ())
                      if not str(w).startswith(CUTAWAY_AT) and str(w) != LINE_CUTS)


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


def cutaway_render_prompt(contract, index: int, role: str, second_angle: bool, aspect: str = "9:16") -> str:
    """Keyframe/video direction for the insert (or the second story angle) of a location block."""
    beat = "SECOND CAMERA ANGLE of the same moment" if second_angle else "CUTAWAY"
    return (
        f"MUSIC VIDEO — SHOT {index} {beat}. Same location as the shot: {location_of(contract)}. "
        f"ACTION: {cutaway_of(contract)}. FRAMING: medium or wide, a different camera angle from the main shot; "
        "the singer is NOT singing: lips closed, no talking. "
        f"WORLD: {_world(contract)}. ROLE: {role}. "
        "IDENTITY: keep the exact face, young age, face fullness, soft jawline, smooth skin, skin tone, hairline and "
        f"outfit of FACE_FRONT / BODY_FULL. {SINGLE_TAKE} "
        "Photorealistic, cinematic music-video look; no text, no subtitles, no captions, no logos, no watermark. "
        f"{orientation(aspect)}; never a collage, split screen, panels, borders or letterbox."
    )


def plan_payload(shots: list[dict], spans: list[tuple[float, float]], *, duration_s: int, aspect: str,
                 vocal_start_s: Optional[float], line_cuts: bool = False) -> dict:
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
        if line_cuts:
            world.append(LINE_CUTS)
        if shot.get("cutaway_at") is not None and a < float(shot["cutaway_at"]) < b:
            world.append(f"{CUTAWAY_AT}{float(shot['cutaway_at']):.2f}")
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


def shot_render_prompt(contract, index: int, count: int, role: str, aspect: str = "9:16") -> str:
    """Per-shot direction for keyframe and video. Replaces the continuous-take locks."""
    performance = "TYPE: performance" in contract.action
    if performance:
        framing = ("FRAMING: CLOSE-UP, head and shoulders, the face fills about a third of the frame height "
                   "(the closest shot of the clip); frontal or three-quarter, face and mouth clearly visible and lit. "
                   "An instrument may show only at the frame edge.")
    else:
        framing = ("FRAMING: cinematic story shot, medium or wide - never a face close-up (close-ups are for the "
                   "sung shots). He keeps moving through the WHOLE take "
                   "(walking, turning, doing the action), and the camera moves with him as written in CAMERA; "
                   "not a slow zoom onto a still person. The singer is NOT singing: lips closed, no talking.")
    return (
        f"MUSIC VIDEO — SHOT {index}/{count}. A hard cut precedes this shot: it is a NEW composition, not a "
        "continuation of the previous frame. "
        f"{contract.action}. START: {contract.start_state}. END: {contract.end_state}. "
        f"WORLD: {_world(contract)}. {framing} "
        f"ROLE: {role}. IDENTITY: FACE_FRONT=frontal face, FACE_3Q=turned-face geometry, BODY_FULL=body; "
        "keep the exact face, young age, face fullness, soft jawline, smooth skin, skin tone and hairline of "
        "FACE_FRONT in every shot; relaxed face, lips closed in the still frame, bright soft light on the face. "
        f"{SINGLE_TAKE} "
        "Photorealistic, cinematic music-video look; no text, no subtitles, no captions, no logos, no watermark, "
        "no extra limbs, no duplicates. "
        f"{orientation(aspect)}; never a collage, split screen, "
        "triptych, panels, borders or letterbox."
    )


def silent_contract(contract):
    """The same shot filmed without singing (avatar refused or face too small): a story shot whose action
    no longer says 'sings' - on 23.12 Kling opened the mouth when told both 'sings' and 'lips closed'."""
    import dataclasses
    action = str(contract.action).replace("TYPE: performance", "TYPE: story")
    action = re.sub(r"(?i)\bsing(?:s|ing)?\b(?: to (?:the )?camera)?", "listens silently", action)
    return dataclasses.replace(contract, action=action)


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


# ---------- semantic plan: shots on the song's lines (spec «смысловая режиссура», 22.12) ----------

def _majority(values, default):
    values = [v for v in values if v]
    return max(set(values), key=values.count) if values else default


def line_blocks(song, bounds, treatment: dict) -> list[dict]:
    """One block per scene: its lines, section, loudness, the rule's shot type, location and light."""
    from neyrobot_prod import song_map as sm
    meta = treatment.get("lines") or {}
    locations = treatment.get("locations") or []
    blocks = []
    voiced = 0
    for i, (a, b) in enumerate(zip(bounds, bounds[1:]), start=1):
        lines = sm.lines_between(song, a, b)
        section = _majority([ln.section for ln in lines], "instrumental")
        energy = sm.energy_level(song, a, b)
        # The rule, not chance (spec v3): sung blocks alternate - the hero sings to camera, then a story scene
        # in motion while the song goes on as voice-over, then sings again. A block without words is story.
        kind = "story"
        if lines:
            kind = "performance" if voiced % 2 == 0 else "story"
            voiced += 1
        location = next((loc for loc in locations if section in loc.get("sections", ())), None)
        blocks.append({
            "shot": i, "start": float(a), "end": float(b), "section": section, "energy": energy, "type": kind,
            "lines": [{"id": ln.id, "start": ln.start, "end": ln.end, "text": ln.text,
                       "meaning": (meta.get(ln.id) or {}).get("meaning", ""),
                       "emotion": (meta.get(ln.id) or {}).get("emotion", "")} for ln in lines],
            "location": (location or {}).get("name", ""),
            "light": (treatment.get("light") or {}).get(section, ""),
            "camera": (treatment.get("camera") or {}).get(energy, ""),
        })
    return blocks


def build_line_request(*, treatment: dict, blocks: list[dict], music_brief: str, video_brief: str,
                       duration_s: float, vocal_start_s: Optional[float]) -> str:
    locs = "\n".join(f"  - {loc['name']}: {loc['look']} (meaning: {loc.get('meaning', '')}; sections: "
                     f"{', '.join(loc.get('sections', ())) or 'any'})" for loc in treatment["locations"])
    world = treatment.get("world") or {}
    world_line = (f"World: hero = {world.get('hero') or 'the singer'}; setting = {world.get('setting') or 'as the treatment'}; "
                  f"visible attributes to use = {', '.join(world.get('attributes') or ()) or 'from the treatment'}.\n")
    rows = []
    for blk in blocks:
        lines = "; ".join(f"{ln['id']} \"{ln['text']}\" = {ln['meaning'] or '?'} ({ln['emotion'] or '?'})"
                          for ln in blk["lines"]) or "no words (music only)"
        rows.append(f"  shot {blk['shot']}: {blk['start']:.2f}-{blk['end']:.2f} s, {blk['section']}, loudness "
                    f"{blk['energy']}, type {blk['type']}, suggested location {blk['location'] or 'free'}, "
                    f"light {blk['light'] or 'free'}, camera {blk['camera'] or 'free'}; lines: {lines}")
    return (
        "You are the director of a music video. The idea is approved; now write the SHOT LIST. Each shot is one "
        "scene in ONE location and covers the song lines listed for it: the shot must show what THOSE lines mean "
        "and feel, as the treatment intends (meaning, not literal words). "
        "The person from the reference photos is the singer and appears in every shot with the same face and age. "
        "No other named people, brands or text on screen. Never write the lyrics into any field.\n"
        "Shot type is fixed per shot: 'performance' = the singer sings to camera, close or medium close-up, face "
        "fully visible, attributes of his world clearly visible behind him; it is always the CLOSEST shot of the "
        "clip (head and shoulders); he only sings, with relaxed hands or small natural gestures, or sings while "
        "playing an instrument of his world with the instrument at the frame edge - no held gesture or ritual pose "
        "while singing (rituals belong to story shots); "
        "'story' = medium or wide, never a face close-up; the singer does NOT sing (lips closed) while the song "
        "continues as voice-over: a clear "
        "physical action in motion that belongs to his world (walking somewhere, doing his work, taking part in "
        "a ritual of that world) with a moving camera - never an empty shot where he only stands or looks. Crowds stay "
        "blurred and still behind him.\n"
        "Every shot has a 'cutaway': a short second beat in the SAME location (a gesture, a detail, a look, a "
        "walk), lips closed, that illustrates ONE line of the shot named in cutaway_line (prefer a line after "
        "the first). location_name is EXACTLY one of the treatment locations; a chorus always uses the chorus "
        "location. One action and one simple camera move per shot, something an AI video model can film in one "
        "take. start_state and end_state are in the same location. Shot 1 shows the singer's face (face "
        "'visible'). Set wardrobe to exactly 'same as reference' unless the VIDEO BRIEF asks for other clothing. "
        "'why' = one English sentence: why this image for these lines. emotion is one of: sad, nostalgic, "
        "dramatic, neutral, joyful, playful, defiant.\n"
        f"Treatment idea: {treatment.get('logline_ru', '')} Arc: {treatment.get('arc_ru', '')}\n"
        f"{world_line}Locations:\n{locs}\nMotifs: {', '.join(treatment.get('motifs') or ()) or 'none'}. "
        f"Forbidden: {', '.join(treatment.get('forbidden') or ()) or 'nothing extra'}.\n"
        f"Duration: {duration_s:g} s. Vocal start: {vocal_start_s if vocal_start_s is not None else 'unknown'} s.\n"
        f"Shots (timeline fixed):\n" + "\n".join(rows) + "\n"
        'Return ONE JSON object: {"shots": [{"shot": 1, "type": "performance|story", "face": "visible|hidden", '
        '"location_name": "...", "location": "extra detail of the place, may be empty", "wardrobe": "...", '
        '"camera": "...", "action": "...", "cutaway": "...", "cutaway_line": "L2", "lyric_refs": ["L1", "L2"], '
        '"why": "...", "emotion": "...", "start_state": "...", "end_state": "..."}]} '
        f"with exactly {len(blocks)} shots, all text in English.\n\n"
        f"MUSIC BRIEF:\n{(music_brief or '').strip()[:1200]}\n\nVIDEO BRIEF:\n{(video_brief or '').strip()[:2500]}"
    )


def _location_look(name: str, treatment: dict, fallback: str) -> tuple[str, str]:
    key = str(name or "").strip().lower()
    for loc in treatment.get("locations") or []:
        if loc["name"].lower() == key:
            return loc["name"], loc["look"]
    loc = (treatment.get("locations") or [{}])[0]
    return loc.get("name", ""), loc.get("look", fallback)


# Story takes drifted into a slow push-in on a still hero (staging 23.12). Each story shot gets a real camera
# move with the hero; the rotation keeps two story shots from moving alike.
CAMERA_MOVES = (
    "tracking shot alongside him at walking pace",
    "the camera follows him from behind, then he turns his head",
    "slow orbit around him while he moves",
    "handheld camera walking with him, slightly ahead",
    "low angle crane up as he moves forward",
)
_STILL_CAMERA = ("push", "dolly in", "zoom", "static", "steady", "slow move in")


def story_camera(camera: str, index: int) -> str:
    text = " ".join(str(camera or "").split())
    if not text or any(word in text.lower() for word in _STILL_CAMERA):
        return CAMERA_MOVES[(index - 1) % len(CAMERA_MOVES)]
    return text


def refine_line_shot(shot: dict, raw: dict, blk: dict, treatment: dict) -> dict:
    """Semantic fields of one shot, validated against its block; the rule's type wins."""
    from neyrobot_prod import music_mood as mm
    ids = [ln["id"] for ln in blk["lines"]]
    name = raw.get("location_name") or blk["location"]
    name, look = _location_look(name, treatment, shot["location"])
    detail = _text(raw.get("location"), 120)
    if blk["section"] == "chorus" and blk["location"]:  # every chorus in the same place
        name, look = _location_look(blk["location"], treatment, shot["location"])
        detail = ""
    refs = [r for r in (raw.get("lyric_refs") or []) if r in ids] or ids
    line = raw.get("cutaway_line") if raw.get("cutaway_line") in ids else (ids[len(ids) // 2] if ids else None)
    if line == (ids[0] if ids else None) and len(ids) > 1:
        line = ids[1]  # the insert cannot open the scene
    cut_line = next((ln for ln in blk["lines"] if ln["id"] == line), None)
    emotion = _text(raw.get("emotion"), 20).lower()
    if emotion not in mm.EMOTIONS:
        emotion = _majority([ln["emotion"] for ln in blk["lines"]], "")
    shot.update({
        "type": blk["type"],
        "location_name": name,
        "location": _text(f"{look}; {detail}" if detail else look, 300),
        "lyric_refs": refs,
        "cutaway_line": line,
        "cutaway_at": (cut_line["start"] - 0.12) if cut_line else None,
        "why": _text(raw.get("why"), 240) or _text("; ".join(ln["meaning"] for ln in blk["lines"] if ln["meaning"]), 240),
        "mood": ", ".join(x for x in (emotion, blk.get("light")) if x),
        "section": blk["section"],
    })
    if not shot["camera"] and blk.get("camera"):
        shot["camera"] = blk["camera"]
    if shot["type"] == "story":
        shot["camera"] = story_camera(shot["camera"], blk["shot"])
    return shot


def parse_line_shots(raw: str, blocks: list[dict], treatment: dict) -> list[dict]:
    shots = parse_shots(_with_location_names(raw, treatment), len(blocks))
    raw_shots = json.loads(re.search(r"\{.*\}", str(raw), re.S).group(0))["shots"]
    return [refine_line_shot(shot, r if isinstance(r, dict) else {}, blk, treatment)
            for shot, r, blk in zip(shots, raw_shots, blocks)]


def _with_location_names(raw: str, treatment: dict) -> str:
    """parse_shots needs a location; a shot that only names its treatment location gets its look."""
    match = re.search(r"\{.*\}", str(raw or ""), re.S)
    if not match:
        raise ValueError("no JSON object in shot list")
    data = json.loads(match.group(0))
    for shot in data.get("shots") or []:
        if isinstance(shot, dict) and not _text(shot.get("location")):
            shot["location"] = _location_look(shot.get("location_name"), treatment, "the treatment location")[1]
    return json.dumps(data, ensure_ascii=False)
