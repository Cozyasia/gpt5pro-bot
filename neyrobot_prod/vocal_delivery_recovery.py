"""Offer the retry button for vocal clips whose Telegram upload was cut off by a restart.

A finished clip is saved as <user_id>/<token>_video.mp4 before upload and
deleted after a successful one; a failed upload shows a "retry delivery"
button. A restart mid-upload (seen on staging: a deploy during the upload)
killed the process before that button was sent, so the user had a finished,
paid-for clip and no way to get it.

On start-up the bot now finds saved clips younger than a day that nobody was
notified about, and sends their owner the same retry button. A marker file
makes sure each clip is announced once.
"""
from __future__ import annotations

import os
import re
import time

MAX_AGE_S = 24 * 3600
_VIDEO = re.compile(r"([0-9a-f]{12})_video\.mp4")


def find_undelivered(artifact_dir: str, now: float | None = None, max_age_s: float = MAX_AGE_S) -> list[tuple[int, str]]:
    """(user_id, token) of saved, unannounced clips, oldest first."""
    now = time.time() if now is None else now
    found = []
    if not os.path.isdir(artifact_dir):
        return found
    for user_entry in os.scandir(artifact_dir):
        if not user_entry.is_dir(follow_symlinks=False) or not user_entry.name.isdigit():
            continue
        for entry in os.scandir(user_entry.path):
            if entry.name.endswith("_video.mp4.notified") and not os.path.exists(entry.path[:-len(".notified")]):
                try:
                    os.unlink(entry.path)  # the clip was delivered or pruned; drop its marker
                except OSError:
                    pass
                continue
            match = _VIDEO.fullmatch(entry.name)
            if not match or not entry.is_file(follow_symlinks=False):
                continue
            try:
                st = entry.stat()
            except OSError:
                continue
            if st.st_size < 512 or now - st.st_mtime > max_age_s:
                continue
            if os.path.exists(entry.path + ".notified"):
                continue
            found.append((st.st_mtime, int(user_entry.name), match.group(1)))
    return [(uid, token) for _, uid, token in sorted(found)]


def mark_notified(artifact_dir: str, user_id: int, token: str) -> None:
    path = os.path.join(artifact_dir, str(int(user_id)), f"{token}_video.mp4.notified")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(str(int(time.time())))


MESSAGE = (
    "⚠️ Ваш AI-клип был готов, но бот перезапустился во время отправки файла. "
    "Клип сохранён — нажмите кнопку, чтобы получить его. Повторная генерация не запускается."
)
