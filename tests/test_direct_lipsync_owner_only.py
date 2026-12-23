# -*- coding: utf-8 -*-
"""/lip_sync_video calls paid Kling Lip Sync without customer billing, so it is
owner-only.  Source-level checks: main.py is too heavy to import here."""
from __future__ import annotations

import re
import unittest
from pathlib import Path

MAIN = (Path(__file__).resolve().parents[1] / "main.py").read_text(encoding="utf-8")


def _body(name: str) -> str:
    m = re.search(rf"^async def {name}\(.*?(?=^(?:async )?def |\Z)", MAIN, re.S | re.M)
    assert m, name
    return m.group(0)


class DirectLipsyncOwnerOnlyTests(unittest.TestCase):
    def test_gate_compares_with_owner_id(self):
        m = re.search(r"^def _direct_lipsync_allowed\(.*?(?=^(?:async )?def )", MAIN, re.S | re.M)
        self.assertIsNotNone(m)
        self.assertIn("OWNER_ID", m.group(0))

    def test_command_name_is_rebound_to_the_owner_gate(self):
        impl = MAIN.index("_cmd_lip_sync_video_impl = cmd_lip_sync_video")
        defs = [m.start() for m in re.finditer(r"^async def cmd_lip_sync_video\(", MAIN, re.M)]
        self.assertEqual(len(defs), 2)
        self.assertLess(defs[0], impl)
        self.assertLess(impl, defs[1])
        wrapper = MAIN[defs[1]:defs[1] + 600]
        self.assertLess(wrapper.index("_direct_lipsync_allowed(update)"), wrapper.index("await _cmd_lip_sync_video_impl("))
        self.assertIn('CommandHandler("lip_sync_video", cmd_lip_sync_video)', MAIN)

    def test_flow_is_entered_only_through_the_gated_command(self):
        setters = re.findall(r'_DIRECT_LIPSYNC_STAGE\] = "video"', MAIN)
        self.assertEqual(len(setters), 1)
        impl = MAIN[MAIN.index("async def cmd_lip_sync_video("):MAIN.index("_cmd_lip_sync_video_impl = ")]
        self.assertIn('_DIRECT_LIPSYNC_STAGE] = "video"', impl)


if __name__ == "__main__":
    unittest.main()
