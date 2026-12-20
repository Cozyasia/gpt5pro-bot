"""Age and skin lock for image prompts built from a user's portrait.

Staging (Dec 20): a man in his early twenties came back 10-15 years older in
five keyframes in a row. Causes found in our own prompts:
* "do not smooth skin" read as "add texture": pores, folds, eye bags;
* a dramatic mood was acted out with a tense face (frown, nasolabial folds);
* hard cinematic side light carved every skin irregularity.
The lock below states the age through the source photo, keeps skin exactly as
smooth as the source, moves emotion off the facial muscles and asks for soft
light on the face. It goes first AND last in a prompt, because the long
director brief in between otherwise wins.
"""

AGE_LOCK = (
    "AGE AND SKIN LOCK (highest priority): the person must look exactly as young as in FACE_FRONT; "
    "never older. Match FACE_FRONT skin exactly: the same smoothness, evenness and tone. "
    "Do not add wrinkles, forehead lines, crow's feet, nasolabial folds, under-eye bags, dark circles, "
    "sagging, pores, blemishes or stubble shadow that FACE_FRONT does not show. Do not add weight or "
    "puffiness to the face, and never slim it either: keep the same face width, the same fullness of the cheeks, "
    "the same soft jawline and chin as FACE_FRONT (no sharper cheekbones, no hollow cheeks, no chiseled jaw). "
    "Keep the facial muscles relaxed: relaxed brow (no frown, no raised brows), calm eyes; in this still frame "
    "the lips are CLOSED (singing is added later), never open. Convey mood through light, setting, posture and gaze, "
    "never through facial tension. Light the face brightly with a soft, diffused, flattering key light from the "
    "front, as in a studio portrait, even when the scene is dark, at dusk or at night; keep hard side light, deep "
    "shadows, heavy grain and gritty texture off the face. Other references never override age, face shape or skin."
)

CLOTHING_LOCK = (
    "CLOTHING LOCK: the person wears exactly the outfit shown in BODY_FULL / SCENE_REFERENCE / FACE_FRONT. "
    "A uniform stays that uniform: same jacket, shirt, tie, shoulder boards, rank stars, insignia and badges. "
    "Change clothing only where the brief gives a WARDROBE other than 'same as reference'; a setting, mood or "
    "weather never changes the outfit (no coats, jackets or costumes the references do not show)."
)

REFERENCE_VIEW_LOCK = (
    "Depict the same person at exactly the apparent age in the source, never older. "
    "Keep the skin exactly as smooth and even as in the source: add no wrinkles, folds, eye bags, pores or "
    "texture the source does not show, and do not reshape or beautify the face. Relaxed neutral expression."
)


def lock(prompt: str) -> str:
    """Wrap a prompt with the age and clothing locks at both ends."""
    return f"{AGE_LOCK} {CLOTHING_LOCK} {prompt} FINAL CHECK — {AGE_LOCK} {CLOTHING_LOCK}"
