# -*- coding: utf-8 -*-
"""Internal diagnostics are owner-only; personal diag_limits/diag_access stay open."""
from __future__ import annotations

import asyncio
import re
import types
import unittest
from pathlib import Path

MAIN = (Path(__file__).resolve().parents[1] / "main.py").read_text(encoding="utf-8")
BLOCK = re.search(r"^_OWNER_ONLY_DIAG_COMMANDS = \(.*?(?=^def build_application)", MAIN, re.S | re.M).group(0)


def run_block(owner_id: int):
    calls: list[str] = []
    env: dict = {"OWNER_ID": owner_id, "Update": object, "ContextTypes": types.SimpleNamespace(DEFAULT_TYPE=object)}

    def make(name):
        async def cmd(update, context):
            calls.append(name)
        return cmd

    for name in re.findall(r'"(cmd_[a-z_]+)"', BLOCK):
        env[name] = make(name)
    env["cmd_diag_limits"] = make("cmd_diag_limits")
    exec(BLOCK, env)
    return env, calls


def upd(uid):
    return types.SimpleNamespace(effective_user=types.SimpleNamespace(id=uid))


class DiagOwnerOnlyTests(unittest.TestCase):
    def test_non_owner_gets_nothing(self):
        env, calls = run_block(owner_id=1)
        asyncio.run(env["cmd_provider_status"](upd(2), None))
        asyncio.run(env["cmd_test_live_search"](upd(2), None))
        self.assertEqual(calls, [])

    def test_owner_runs_the_command(self):
        env, calls = run_block(owner_id=1)
        asyncio.run(env["cmd_diag_yookassa"](upd(1), None))
        self.assertEqual(calls, ["cmd_diag_yookassa"])

    def test_no_owner_configured_blocks_everyone(self):
        env, calls = run_block(owner_id=0)
        asyncio.run(env["cmd_diag_video"](upd(0), None))
        self.assertEqual(calls, [])

    def test_personal_diagnostics_stay_open(self):
        self.assertNotIn('"cmd_diag_limits"', BLOCK)
        self.assertNotIn('"cmd_diag_access"', BLOCK)
        env, calls = run_block(owner_id=1)
        asyncio.run(env["cmd_diag_limits"](upd(2), None))
        self.assertEqual(calls, ["cmd_diag_limits"])

    def test_every_gated_name_is_registered_as_a_command(self):
        for name in re.findall(r'"(cmd_[a-z_]+)"', BLOCK):
            self.assertRegex(MAIN, rf'CommandHandler\("[a-z_]+",\s*{name}\)')


if __name__ == "__main__":
    unittest.main()
