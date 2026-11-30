import ast
from pathlib import Path

def test_voice_registration_does_not_shadow_existing_callback_handler():
    tree = ast.parse(Path("ops/apply_voice_quality_command.py").read_text())
    replacement = next(n.value.right.value for n in tree.body if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "replacement" for t in n.targets))
    patched = ast.parse("def build_application():\n    CallbackQueryHandler(existing)\n" + replacement)
    imports = [a.asname or a.name for n in ast.walk(patched) if isinstance(n, ast.ImportFrom) for a in n.names]
    assert "CallbackQueryHandler" not in imports
    assert "VoiceStudioCallbackHandler" in imports
