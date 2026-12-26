"""Mood profile of a song for the music-video renderers.

One language-model call reads the sung lyrics (Whisper text of the selected
fragment) and the user's clip description and returns a small JSON profile.
The profile drives the avatar's facial expression and the scenes' camera
tempo, so a ballad is not sung with a grin and a playful track is not sung
with a frozen face. Lyrics are sent only to the model, never logged.
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass

EMOTIONS = ("sad", "nostalgic", "dramatic", "neutral", "joyful", "playful", "defiant")
ENERGY = ("low", "medium", "high")
SMILE = ("never", "rare", "allowed", "frequent")

LABELS_RU = {
    "sad": "грусть", "nostalgic": "ностальгия", "dramatic": "драма", "neutral": "спокойное",
    "joyful": "радость", "playful": "игривое, с юмором", "defiant": "дерзкое, уверенное",
}
_SMILE_DEFAULT = {"sad": "never", "nostalgic": "rare", "dramatic": "never", "neutral": "rare",
                  "joyful": "frequent", "playful": "frequent", "defiant": "rare"}
_JOY = ("весел", "радост", "счаст", "улыб", "смеш", "юмор", "праздн", "танц", "happy", "joy", "fun", "party", "smil")
_SAD = ("груст", "печал", "тоск", "слёз", "слез", "потер", "прощ", "память", "войн", "погиб", "одиноч", "sad", "loss", "tears")


@dataclass(frozen=True)
class MoodProfile:
    emotion: str
    energy: str
    smile: str
    expression: str
    camera: str
    source: str = "model"

    def to_dict(self) -> dict:
        return asdict(self)

    @property
    def label_ru(self) -> str:
        return LABELS_RU.get(self.emotion, self.emotion)


def _pick(value, allowed, default):
    value = str(value or "").strip().lower()
    return value if value in allowed else default


def _short(value, limit=300) -> str:
    return " ".join(str(value or "").split())[:limit]


def profile_from_dict(data) -> MoodProfile:
    if not isinstance(data, dict):
        raise ValueError("mood profile must be an object")
    emotion = _pick(data.get("emotion"), EMOTIONS, "")
    if not emotion:
        raise ValueError("unknown emotion")
    return MoodProfile(
        emotion=emotion,
        energy=_pick(data.get("energy"), ENERGY, "medium"),
        smile=_pick(data.get("smile"), SMILE, _SMILE_DEFAULT[emotion]),
        expression=_short(data.get("expression")),
        camera=_short(data.get("camera")),
        source=_pick(data.get("source"), ("model", "keywords", "cache"), "model"),
    )


def build_request(lyrics: str, description: str) -> str:
    lyrics = _short(lyrics, 2500) or "(lyrics not recognised)"
    description = _short(description, 900) or "(no description)"
    return (
        "Classify the mood of this song fragment for a music video. Judge by the meaning of the lyrics first, "
        "then the user's description. Return ONE JSON object only: "
        '{"emotion": one of ' + json.dumps(list(EMOTIONS)) + ', "energy": one of ' + json.dumps(list(ENERGY))
        + ', "smile": one of ' + json.dumps(list(SMILE))
        + ', "expression": "<one English sentence: the singer\'s facial expression and eyes>", '
        '"camera": "<one English sentence: camera tempo and movement that fits>"}. '
        "Hip-hop, humorous or playful R&B may smile; ballads about loss, war or parting must not.\n\n"
        f"LYRICS:\n{lyrics}\n\nUSER DESCRIPTION:\n{description}"
    )


def parse_response(raw: str) -> MoodProfile:
    text = str(raw or "")
    match = re.search(r"\{.*\}", text, re.S)
    if not match:
        raise ValueError("no JSON object in mood response")
    return profile_from_dict(json.loads(match.group(0)))


def keyword_profile(lyrics: str, description: str) -> MoodProfile:
    """Fallback when the model call fails: neutral unless the words clearly say otherwise."""
    text = f"{lyrics} {description}".lower()
    sad = sum(text.count(w) for w in _SAD)
    joy = sum(text.count(w) for w in _JOY)
    emotion = "sad" if sad > joy else "joyful" if joy > sad else "neutral"
    return MoodProfile(emotion=emotion, energy="medium", smile=_SMILE_DEFAULT[emotion],
                       expression="", camera="", source="keywords")


_SMILE_RULE = {
    "never": "no smiling, no grinning, no laughing",
    "rare": "mostly serious; at most a brief, faint smile where the words are warm",
    "allowed": "smiles are fine where the words are light",
    "frequent": "smiling and playful expressions fit the song",
}


def avatar_lines(profile: MoodProfile) -> str:
    parts = [f"EMOTION: {profile.emotion}, energy {profile.energy}; {_SMILE_RULE[profile.smile]}."]
    if profile.expression:
        parts.append(f"FACE: {profile.expression}")
    return " ".join(parts)


def scene_lines(profile: MoodProfile) -> str:
    parts = [f"MOOD: {profile.emotion}, energy {profile.energy}."]
    if profile.camera:
        parts.append(f"CAMERA: {profile.camera}")
    return " ".join(parts)


def for_scene(profile: MoodProfile, contract) -> MoodProfile:
    """The clip's mood with this scene's own emotion (semantic plan: '| MOOD: <emotion>, <light>').

    A verse and a chorus can feel different; the smile rule follows the scene's emotion,
    energy and expression stay the clip's."""
    from dataclasses import replace
    action = str(getattr(contract, "action", "") or "")
    if " | MOOD: " not in action:
        return profile
    emotion = action.split(" | MOOD: ", 1)[1].split(" | ", 1)[0].split(",", 1)[0].strip().lower()
    if emotion not in EMOTIONS or emotion == profile.emotion:
        return profile
    return replace(profile, emotion=emotion, smile=_SMILE_DEFAULT[emotion], expression="")
