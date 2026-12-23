"""Free automatic checks of one rendered shot (OpenCV, no provider calls).

Spec rule 10: defects must not reach the user. Tuned on the 60 s staging clip
(22.12): shot 1 carried burned-in pseudo-subtitles, shot 2 morphed a corridor
into another hall.

* text_line: a static, high-contrast horizontal text band that the first
  frame does not have (subtitles, captions, logos added by the model);
* location_change: the background colour distribution at the end of the
  take is far from the start (a morph into another place);
* face_visible: a frontal face in the middle of a take that must show one.
"""
from __future__ import annotations

import os

import cv2
import numpy as np

SAMPLE_FPS = 2.0
# Staging 22.12: the corridor-to-hall morph scored 0.465, clean shots 0.23-0.32.
MORPH_THRESHOLD = 0.40


def sample_frames(path: str, fps: float = SAMPLE_FPS, width: int = 360) -> list[np.ndarray]:
    cap = cv2.VideoCapture(path)
    src_fps = cap.get(cv2.CAP_PROP_FPS) or 24.0
    step = max(1, int(round(src_fps / fps)))
    frames, i = [], 0
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        if i % step == 0:
            h, w = frame.shape[:2]
            frames.append(cv2.resize(frame, (width, int(h * width / w)), interpolation=cv2.INTER_AREA))
        i += 1
    cap.release()
    return frames


def _text_boxes(frame: np.ndarray) -> list[tuple[int, int, int, int]]:
    """Horizontal bands of dense, sharp vertical strokes: how rendered text looks."""
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    h, w = gray.shape
    grad = cv2.morphologyEx(gray, cv2.MORPH_GRADIENT, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)))
    _, bw = cv2.threshold(grad, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
    bw = cv2.morphologyEx(bw, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (max(9, w // 30), 3)))
    contours, _ = cv2.findContours(bw, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    words = sorted(cv2.boundingRect(c) for c in contours)
    words = [b for b in words if 0.012 * h <= b[3] <= 0.05 * h and b[2] >= 1.5 * b[3]]
    lines: list[list[int]] = []  # words on one baseline with small gaps form one line
    for x, y, bw_, bh in words:
        for line in lines:
            lx, ly, lw, lh = line
            same_row = min(ly + lh, y + bh) - max(ly, y) >= 0.5 * min(lh, bh)
            if same_row and x - (lx + lw) <= 0.08 * w:
                nx, ny = min(lx, x), min(ly, y)
                line[:] = [nx, ny, max(lx + lw, x + bw_) - nx, max(ly + lh, y + bh) - ny]
                break
        else:
            lines.append([x, y, bw_, bh])
    boxes = []
    for x, y, bw_, bh in lines:
        if not (0.012 * h <= bh <= 0.06 * h and 0.25 * w <= bw_ <= 0.95 * w and bw_ >= 6 * bh):
            continue
        roi = grad[y:y + bh, x:x + bw_]
        strokes = np.abs(np.diff(roi.astype(np.int16), axis=1)) > 40
        if strokes.mean() > 0.12:  # many sharp vertical edges per pixel: letters, not a horizon
            boxes.append((x, y, bw_, bh))
    return boxes


def _same_band(a, b, tol: float) -> bool:
    return abs(a[1] - b[1]) <= tol and abs((a[0] + a[2] / 2) - (b[0] + b[2] / 2)) <= 4 * tol


def text_line(frames: list[np.ndarray], min_share: float = 0.4) -> bool:
    """True when a text band persists at one place in most frames but not in the first."""
    if len(frames) < 3:
        return False
    tol = frames[0].shape[0] * 0.02
    first = _text_boxes(frames[0])
    boxes = [_text_boxes(f) for f in frames[1:]]
    candidates = [b for bs in boxes for b in bs if not any(_same_band(b, f, tol) for f in first)]
    for cand in candidates:
        hits = sum(1 for bs in boxes if any(_same_band(cand, b, tol) for b in bs))
        if hits / len(boxes) >= min_share:
            return True
    return False


def _subtitle_glyphs_in_row(frame: np.ndarray) -> int:
    """Largest number of subtitle-like glyphs in one row band: white strokes with a dark outline,
    spread over a third of the width. Kling Avatar drew pseudo-lyrics across the chest (staging 23.12)
    from the very first frame, which text_line (new text vs the first frame) cannot see."""
    width = frame.shape[1]
    b, g, r = cv2.split(frame.astype(np.int16))
    mn = np.minimum(np.minimum(b, g), r)
    mx = np.maximum(np.maximum(b, g), r)
    white = ((mn > 185) & (mx - mn < 45)).astype(np.uint8)
    outlined = white & cv2.dilate((mx < 70).astype(np.uint8), np.ones((3, 3), np.uint8))
    n, _lab, stats, _c = cv2.connectedComponentsWithStats(cv2.dilate(white, np.ones((2, 2), np.uint8)), connectivity=8)
    glyphs = []
    for i in range(1, n):
        x, y, w, h, area = stats[i]
        if 4 <= h <= 22 and 2 <= w <= 30 and 10 <= area <= 260 and outlined[y:y + h, x:x + w].sum() >= 0.25 * area:
            glyphs.append((x, y, w, h))
    best = 0
    for top in range(0, frame.shape[0], 4):
        band = [gl for gl in glyphs if top <= gl[1] + gl[3] / 2 < top + 20]
        if len(band) >= 7:
            xs = sorted(gl[0] for gl in band)
            if xs[-1] - xs[0] >= 0.35 * width:
                best = max(best, len(band))
    return best


def subtitles(frames: list[np.ndarray], min_frames: int = 3) -> bool:
    """Burned-in captions in at least min_frames sampled frames (2 fps, 360 px wide)."""
    return sum(1 for f in frames if _subtitle_glyphs_in_row(f)) >= min_frames


def _hist(frame: np.ndarray) -> np.ndarray:
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    hist = cv2.calcHist([hsv], [0, 1], None, [24, 16], [0, 180, 0, 256])
    return cv2.normalize(hist, hist).flatten()


def location_change(frames: list[np.ndarray]) -> float:
    """Largest colour-distribution distance from the first frame (Bhattacharyya, 0..1)."""
    if len(frames) < 3:
        return 0.0
    ref = _hist(frames[0])
    return max(float(cv2.compareHist(ref, _hist(f), cv2.HISTCMP_BHATTACHARYYA)) for f in frames[1:])


_FACE = None


def face_visible(frames: list[np.ndarray]) -> bool:
    global _FACE
    if _FACE is None:
        _FACE = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    probe = frames[len(frames) // 2: len(frames) // 2 + 3] or frames
    for frame in probe:
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        if len(_FACE.detectMultiScale(gray, 1.1, 5, minSize=(frame.shape[1] // 10, frame.shape[1] // 10))):
            return True
    return False


_PROFILE = None
YUNET_PATH = os.environ.get("FACE_YUNET_MODEL", "/app/models/face_detection_yunet_2023mar.onnx")
_YUNET = None


def _yunet_share(frame: np.ndarray):
    """YuNet face height share, or None when the model is unavailable."""
    global _YUNET
    if _YUNET is None:
        if not os.path.exists(YUNET_PATH) or not hasattr(cv2, "FaceDetectorYN"):
            return None
        _YUNET = cv2.FaceDetectorYN.create(YUNET_PATH, "", (320, 320), 0.6, 0.3, 5000)
    _YUNET.setInputSize((frame.shape[1], frame.shape[0]))
    _ok, faces = _YUNET.detect(frame)
    if faces is None or not len(faces):
        return 0.0
    return round(float(max(face[3] for face in faces)) / frame.shape[0], 3)


def face_share(image: bytes) -> float:
    """Height of the largest face / image height; 0 when none is found.

    YuNet first: on 23.12 the Haar cascades missed a large three-quarter face (share 0) and the
    sung shot lost its singing. Haar (frontal + profile, both sides) only without the model.
    Staging 23.12 also: the sung shot was framed wider (a guitar in frame) than the silent one."""
    global _FACE, _PROFILE
    if _FACE is None:
        _FACE = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    if _PROFILE is None:
        _PROFILE = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_profileface.xml")
    frame = cv2.imdecode(np.frombuffer(image, np.uint8), cv2.IMREAD_COLOR)
    if frame is None:
        return 0.0
    scale = 640 / max(frame.shape[:2])
    if scale < 1:
        frame = cv2.resize(frame, (int(frame.shape[1] * scale), int(frame.shape[0] * scale)), interpolation=cv2.INTER_AREA)
    yunet = _yunet_share(frame)
    if yunet is not None:
        return yunet
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    best = 0.0
    for cascade in (_FACE, _PROFILE):
        for img in (gray, cv2.flip(gray, 1)):
            for (_x, _y, _w, h) in cascade.detectMultiScale(img, 1.1, 5, minSize=(frame.shape[1] // 14,) * 2):
                best = max(best, h / frame.shape[0])
    return round(best, 3)


def check(path: str, *, need_face: bool = False, morph_threshold: float = MORPH_THRESHOLD) -> dict:
    """{'ok': bool, 'problems': [...], 'drift': float} for one shot file."""
    frames = sample_frames(path)
    problems = []
    if text_line(frames) or subtitles(frames):
        problems.append("text")
    drift = location_change(frames)
    if drift > morph_threshold:
        problems.append("location_change")
    if need_face and frames and not face_visible(frames):
        problems.append("no_face")
    return {"ok": not problems, "problems": problems, "drift": round(drift, 3)}
