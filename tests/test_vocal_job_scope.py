import symtable
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _child(table, name):
    for child in table.get_children():
        if child.get_name() == name:
            return child
    raise AssertionError(f"{name} not found")


class VocalJobScopeTest(unittest.TestCase):
    """Staging 22.12: retiming scene_plan inside _job made it a local of _job, so the job crashed
    with UnboundLocalError right after the keyframe was approved. Harness tests never run _job."""

    def test_job_shadows_no_name_of_start_vocal_clip(self):
        top = symtable.symtable((ROOT / "main.py").read_text(encoding="utf-8"), "main.py", "exec")
        outer = _child(top, "_start_vocal_clip")
        job = _child(outer, "_job")
        outer_locals = {s.get_name() for s in outer.get_symbols() if s.is_local()}
        shadowed = sorted(s.get_name() for s in job.get_symbols()
                          if s.is_local() and not s.is_nonlocal() and s.get_name() in outer_locals)
        self.assertEqual(shadowed, [], "assigning these inside _job hides the outer value: use nonlocal")


if __name__ == "__main__":
    unittest.main()
