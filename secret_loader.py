# -*- coding: utf-8 -*-
"""Small dependency-free loader for Render Secret Files.

Render mounts uploaded secret files at /etc/secrets/<filename> at runtime.
This module reads simple KEY=VALUE files before the application reads os.environ.
Existing environment variables always win over file values.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Iterable

# Presentation Studio v105 bootstrap. This import hook is installed before
# main.py imports presentation_studio, so no monolithic source rewrite is needed.
try:
    from presentation_v105_patch import install_import_hook
    from presentation_short_deck_patch import install_after_v105
    install_import_hook()
    install_after_v105()
except Exception:
    # Secrets must remain available even if an optional presentation patch fails.
    pass

_LOADED_SOURCES: dict[str, str] = {}
_BOOTSTRAPPED = False
_PRESENTATION_V106_PATCHED = False
_PRESENTATION_V107_PATCHED = False
_PRESENTATION_EDUCATIONAL_BUILD_PATCHED = False
_MEDICAL_V108_PATCHED = False
_MEDICAL_CARD_V109_PATCHED = False
_MEDICAL_CARD_V110_PATCHED = False
_MEDICAL_ENGINE_V111_PATCHED = False
_MEDICAL_V114_OVERLAY_PATCHED = False
_GENERAL_TEXT_ROUTER_V114_PATCHED = False
_MODEL_POLICY_V115_PATCHED = False
_RELEASE_VERSION_OWNER_PATCHED = False
_CELEBRITY_SELFIE_PATCHED = False
_SELFIE_COMMANDS_V206_PATCHED = False
_SELFIE_V218_PATCHED = False

DEFAULT_SECRET_PATHS = (
    "/etc/secrets/runway.env",
    "/etc/secrets/runway.txt",
    "/etc/secrets/neyro_bot.env",
    "/etc/secrets/neyrobot.env",
    "/etc/secrets/ai_providers.env",
    "/etc/secrets/providers.env",
    # Compatibility: the user already has this Secret File in Render.
    # It is safe to append RUNWAYML_API_SECRET to it if creating a second file is inconvenient.
    "/etc/secrets/yookassa.env",
    # Native Render services also expose secret files from the service root.
    "runway.env",
    "runway.txt",
    "neyro_bot.env",
    "neyrobot.env",
    "ai_providers.env",
    "providers.env",
    "yookassa.env",
)


def _strip_wrapping_quotes(value: str) -> str:
    value = (value or "").strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
        value = value[1:-1]
    return value.strip()


def parse_secret_file(path: str | os.PathLike[str]) -> dict[str, str]:
    """Parse a tiny .env-like file without shell expansion.

    Supported:
      KEY=value
      export KEY=value
      comments and blank lines

    A file containing only a raw key_... token is treated as RUNWAYML_API_SECRET.
    """
    p = Path(path)
    try:
        raw_text = p.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError):
        return {}

    stripped = raw_text.strip()
    if stripped.startswith("key_") and "=" not in stripped and "\n" not in stripped:
        return {"RUNWAYML_API_SECRET": stripped}

    result: dict[str, str] = {}
    for raw_line in raw_text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if not key or not key.replace("_", "").isalnum() or key[0].isdigit():
            continue
        value = _strip_wrapping_quotes(value)
        if value:
            result[key] = value
    return result


def _activate_staging_credit_file(*, _test_base: Path | None = None) -> bool:
    """Stage-only opt-in with durable scale marker; never silently revert after sales."""
    import sqlite3

    base = _test_base if _test_base is not None else Path("/data/neyronix-live")
    expected_db = str(base / "subs.db")
    flag = base / "credit-scale-v1.approved"
    marker = base / "credit-scale-v1.active"
    token = "NEYRONIX_STAGING_CREDIT_SCALE_V1_APPROVED"
    if os.environ.get("DB_PATH") != expected_db or not flag.is_file():
        return False
    try:
        if flag.read_text(encoding="utf-8").strip() != token:
            return False
        # Explicit Render environment values take priority; never override a denial.
        for key in ("NEYRONIX_USD_CREDITS_ENABLED", "NEYRONIX_WALLET_MIGRATION_VERIFIED"):
            if key in os.environ and os.environ[key].strip().lower() not in ("1", "true", "yes", "on"):
                return False
        with sqlite3.connect(f"file:{expected_db}?mode=ro", uri=True, timeout=5) as db:
            db.execute("PRAGMA query_only=ON")
            if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                return False
            if marker.is_file():
                # After the first purchase the database is no longer empty. The
                # durable marker pins its conversion scale across restarts.
                if marker.read_text(encoding="utf-8").strip() != token:
                    return False
                mode = "durable"
            else:
                for column in ("usd", "luma_usd", "runway_usd", "img_usd"):
                    if db.execute(
                        f"SELECT COUNT(*) FROM wallet WHERE {column} IS NULL OR {column} != 0"
                    ).fetchone()[0]:
                        return False
                for table in ("payment_events", "credit_ledger", "subscriptions", "property_video_charges"):
                    if db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]:
                        return False
                # Exclusive creation prevents accidentally replacing an existing
                # marker. File and SQLite live on the same persistent Render disk.
                try:
                    with marker.open("x", encoding="utf-8") as handle:
                        handle.write(token + "\n")
                        handle.flush()
                        os.fsync(handle.fileno())
                except FileExistsError:
                    if marker.read_text(encoding="utf-8").strip() != token:
                        return False
                mode = "initial"
        os.environ.setdefault("NEYRONIX_USD_CREDITS_ENABLED", "1")
        os.environ.setdefault("NEYRONIX_WALLET_MIGRATION_VERIFIED", "1")
        print(f"[neyronix-staging] credit scale v1 enabled ({mode} marker)")
        return True
    except (OSError, UnicodeError, sqlite3.Error, ValueError) as exc:
        print(f"[neyronix-staging] credit scale remains disabled: {type(exc).__name__}")
        return False


def bootstrap_secret_environment(paths: Iterable[str] | None = None) -> dict[str, str]:
    """Load values from existing secret files into os.environ once.

    Environment variables already set by Render have priority and are never overwritten.
    Returns a mapping of loaded key -> source path.
    """
    global _BOOTSTRAPPED, _PRESENTATION_V106_PATCHED, _PRESENTATION_V107_PATCHED
    global _PRESENTATION_EDUCATIONAL_BUILD_PATCHED
    global _MEDICAL_V108_PATCHED, _MEDICAL_CARD_V109_PATCHED, _MEDICAL_CARD_V110_PATCHED
    global _MEDICAL_ENGINE_V111_PATCHED, _MEDICAL_V114_OVERLAY_PATCHED
    global _GENERAL_TEXT_ROUTER_V114_PATCHED, _MODEL_POLICY_V115_PATCHED
    global _RELEASE_VERSION_OWNER_PATCHED, _CELEBRITY_SELFIE_PATCHED
    global _SELFIE_COMMANDS_V206_PATCHED, _SELFIE_V218_PATCHED

    candidates = tuple(paths or DEFAULT_SECRET_PATHS)
    for path in candidates:
        parsed = parse_secret_file(path)
        if not parsed:
            continue
        for key, value in parsed.items():
            if not (os.environ.get(key) or "").strip():
                os.environ[key] = value
                _LOADED_SOURCES[key] = str(path)
    _activate_staging_credit_file()
    _BOOTSTRAPPED = True

    # This module is imported directly by main.py before the Telegram application
    # is built. Install the canonical V119 /version handler here rather than
    # relying only on Python's optional sitecustomize auto-import.
    if not _RELEASE_VERSION_OWNER_PATCHED:
        try:
            from neyrobot_prod.versioning import install_builder_hook as install_version_owner
            _RELEASE_VERSION_OWNER_PATCHED = bool(install_version_owner())
        except Exception:
            pass

    # v105 has already installed its import hook above. Importing the studio here
    # applies v105 first; v106 then safely patches the resulting class before
    # main.py imports PresentationStudio. No automatic brief-finalization remains.
    if not _PRESENTATION_V106_PATCHED:
        try:
            import presentation_studio as _presentation_studio
            from presentation_v106_patch import patch_module
            patch_module(_presentation_studio)
            _PRESENTATION_V106_PATCHED = True
        except Exception:
            pass

    # v107 must be installed after v106 so final visual/style/palette additions
    # are intercepted before the multipart main-brief collector can see them.
    if not _PRESENTATION_V107_PATCHED:
        try:
            import presentation_studio as _presentation_studio
            from presentation_v107_patch import patch_module
            patch_module(_presentation_studio)
            _PRESENTATION_V107_PATCHED = True
        except Exception:
            pass

    # Non-commercial educational presentations must not be blocked by
    # business-only contact requirements. This wrapper owns only the final build.
    if not _PRESENTATION_EDUCATIONAL_BUILD_PATCHED:
        try:
            import presentation_studio as _presentation_studio
            from presentation_education_build_patch import patch_module as patch_educational_build
            patch_educational_build(_presentation_studio)
            _PRESENTATION_EDUCATIONAL_BUILD_PATCHED = True
        except Exception:
            pass

    # v108 patches main.py medical handlers after they are defined.
    if not _MEDICAL_V108_PATCHED:
        try:
            from medical_v108_patch import install_async
            install_async()
            _MEDICAL_V108_PATCHED = True
        except Exception:
            pass

    # v109 installs PTB handlers before ApplicationBuilder.build() and then waits
    # until v108 is active to patch the medical menu and save workflow.
    if not _MEDICAL_CARD_V109_PATCHED:
        try:
            from medical_card_v109_patch import install_async, install_builder_hook
            from medical_card_v109_security import install as install_medical_card_security
            install_medical_card_security()
            install_builder_hook()
            install_async()
            _MEDICAL_CARD_V109_PATCHED = True
        except Exception:
            pass

    # v110 waits for the complete v108 -> v109 chain, then fixes production save,
    # medical-mode media routing, and clinical response quality.
    if not _MEDICAL_CARD_V110_PATCHED:
        try:
            from medical_card_v110_patch import install_async
            install_async()
            _MEDICAL_CARD_V110_PATCHED = True
        except Exception:
            pass

    # The base medical engine remains modular and installs diagnostics/handlers.
    if not _MEDICAL_ENGINE_V111_PATCHED:
        try:
            from medical_engine_v111 import install_async, install_builder_hook
            install_builder_hook()
            install_async()
            _MEDICAL_ENGINE_V111_PATCHED = True
        except Exception:
            pass

    # v114 overlays strict Structured Outputs, deterministic source checks,
    # improved confidence handling and quieter official-model fallback UX.
    if not _MEDICAL_V114_OVERLAY_PATCHED:
        try:
            from medical_v114_overlay import install_async
            install_async()
            _MEDICAL_V114_OVERLAY_PATCHED = True
        except Exception:
            pass

    # Ordinary text and general image analysis use a separate cost-controlled
    # official OpenAI route. Medical calls remain isolated in the medical engine.
    if not _GENERAL_TEXT_ROUTER_V114_PATCHED:
        try:
            from text_router_v114 import install_async, install_builder_hook
            install_builder_hook()
            install_async()
            _GENERAL_TEXT_ROUTER_V114_PATCHED = True
        except Exception:
            pass

    # v115 updates only the model catalogue/policy. It keeps ordinary chat on
    # GPT-5 mini and prefers GPT-5.6 Luna/Terra for complex paid and medical
    # reasoning when those models are visible to the current API project.
    if not _MODEL_POLICY_V115_PATCHED:
        try:
            from model_policy_v115 import install as install_model_policy
            install_model_policy()
            _MODEL_POLICY_V115_PATCHED = True
        except Exception:
            pass

    # Celebrity Selfie is activated from the same guaranteed main.py bootstrap.
    if not _CELEBRITY_SELFIE_PATCHED:
        try:
            from neyrobot_prod.celebrity_selfie import install_async as install_celebrity_selfie
            install_celebrity_selfie()
            _CELEBRITY_SELFIE_PATCHED = True
        except Exception:
            pass

    # V206 service commands must use this guaranteed bootstrap path.
    if not _SELFIE_COMMANDS_V206_PATCHED:
        try:
            from neyrobot_prod.selfie_commands_v206 import install_async as install_selfie_commands_v206
            install_selfie_commands_v206()
            _SELFIE_COMMANDS_V206_PATCHED = True
        except Exception as exc:
            print(
                f"[neyrobot-prod] selfie commands v206 bootstrap warning: "
                f"{type(exc).__name__}: {exc}"
            )

    # V218 must be installed from this guaranteed main.py bootstrap, not only from
    # repository sitecustomize.py. Render can provide its own sitecustomize module.
    # model_policy_v115 has already installed the legacy V216 stack above, so V218
    # wraps the final ApplicationBuilder and becomes the canonical route owner.
    if not _SELFIE_V218_PATCHED:
        try:
            from neyrobot_prod.selfie_v218_runtime_owner import (
                install_builder_hook as install_selfie_v218_builder,
                install_async as install_selfie_v218,
            )
            builder_ok = bool(install_selfie_v218_builder())
            install_selfie_v218()
            _SELFIE_V218_PATCHED = builder_ok
            print(
                f"[neyrobot-prod] selfie V218 guaranteed bootstrap: "
                f"builder={'on' if builder_ok else 'off'}"
            )
        except Exception as exc:
            print(
                f"[neyrobot-prod] selfie V218 guaranteed bootstrap warning: "
                f"{type(exc).__name__}: {exc}"
            )

    return dict(_LOADED_SOURCES)


def get_secret(*names: str) -> tuple[str, str]:
    """Return the first non-empty value and a safe source label."""
    if not _BOOTSTRAPPED:
        bootstrap_secret_environment()
    for name in names:
        value = (os.environ.get(name) or "").strip()
        if value:
            source_path = _LOADED_SOURCES.get(name)
            if source_path:
                return value, f"Secret File: {Path(source_path).name}"
            return value, f"Environment: {name}"
    return "", "—"


def secret_source(name: str) -> str:
    """Return a safe source label for a specific key, without exposing its value."""
    if not _BOOTSTRAPPED:
        bootstrap_secret_environment()
    source_path = _LOADED_SOURCES.get(name)
    if source_path:
        return f"Secret File: {Path(source_path).name}"
    if (os.environ.get(name) or "").strip():
        return f"Environment: {name}"
    return "—"
