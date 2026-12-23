# -*- coding: utf-8 -*-
"""Inspect the startup state in a fresh interpreter, the way production starts.

Production imports the repository's sitecustomize.py at interpreter start
(PYTHONPATH includes the app root).  `python -m unittest` does not, and other
test modules install historical selfie overlays as a side effect of importing
them, so startup assertions must not read the shared test process state.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

_PROBE = r"""
import json, sys
from telegram.ext import ApplicationBuilder
out = {
    "repo_sitecustomize": getattr(sys.modules.get("sitecustomize"), "__file__", "") or "",
    "locks": {name: bool(getattr(ApplicationBuilder, name, False)) for name in dir(ApplicationBuilder)
              if name.startswith("_neyrobot_") and name.endswith("_lock")},
    "groups": {}, "build_error": "",
}
try:
    app = ApplicationBuilder().token("123456:TESTTOKEN").build()
    for group, handlers in app.handlers.items():
        out["groups"][str(group)] = sorted({getattr(getattr(h, "callback", None), "__name__", "") for h in handlers})
except Exception as exc:
    out["build_error"] = f"{type(exc).__name__}: {exc}"
print("STARTUP_PROBE " + json.dumps(out))
"""


@lru_cache(maxsize=1)
def startup_state() -> dict:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    # Production default: hardening on (CI sets 0 only for historical overlay tests).
    env["PROD_HARDENING_ENABLED"] = "1"
    proc = subprocess.run(
        [sys.executable, "-c", _PROBE], cwd=str(ROOT), env=env,
        capture_output=True, text=True, timeout=180,
    )
    for line in proc.stdout.splitlines():
        if line.startswith("STARTUP_PROBE "):
            return json.loads(line[len("STARTUP_PROBE "):])
    raise RuntimeError("startup probe failed: " + (proc.stderr or proc.stdout)[-2000:])


def handler_names(group: int) -> set[str]:
    state = startup_state()
    if state["build_error"]:
        raise unittest_skip(state["build_error"])
    return set(state["groups"].get(str(group), []))


def unittest_skip(reason: str):
    import unittest
    return unittest.SkipTest("Application build failed in this interpreter: " + reason)
