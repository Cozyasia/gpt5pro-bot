import ast
from pathlib import Path


def test_voice_registration_does_not_shadow_existing_callback_handler():
    tree = ast.parse(Path("main.py").read_text(encoding="utf-8"))
    build = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "build_application")
    imports = [a.asname or a.name for n in ast.walk(build) if isinstance(n, ast.ImportFrom) for a in n.names]
    # A local import of CallbackQueryHandler would make every earlier use in the function fail.
    assert "CallbackQueryHandler" not in imports
    assert "VoiceStudioCallbackHandler" in imports
