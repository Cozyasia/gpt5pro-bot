"""Errors that decide whether a paid provider request may be replaced by another.

Staging (Dec 22): Comet held video create requests past our 120 s read
timeout. The request may still have started (and billed) a task, but we got
no task id, so the avatar fallback launched a second paid Kling task for the
same shot. A create that got no answer is now "uncertain": it is neither
retried nor replaced by another provider.
"""
from __future__ import annotations

CREATE_READ_TIMEOUT_S = 300.0


class ProviderCreateUncertain(RuntimeError):
    """A paid create request got no answer: a task may exist, so nothing else is launched."""


def uncertain_message(caption: str, exc: BaseException) -> str:
    return (f"{caption}: провайдер не ответил на запрос создания ({type(exc).__name__}); "
            "задача могла запуститься, поэтому повторно не запускаю, чтобы не списать дважды.")
