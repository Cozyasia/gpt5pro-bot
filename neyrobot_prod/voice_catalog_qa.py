"""Bounded, durable Eleven v4 listening packs. Never approves or bills a user."""
import csv
import hashlib
import io
import json
import logging
import math
import re
import shutil
import subprocess
import zipfile
from decimal import Decimal
from pathlib import Path
from datetime import datetime, timezone

import httpx

from .comet_voice_preview import MAX_BYTES, prepare_comet_preview
from .voice_catalog import CATALOG_VOICES, preview_key
from .voice_preview_io import disk_lock, write_json
from .voice_quality_test import INSTRUCTIONS, SAMPLE
from .russian_voice_providers import comet_eleven_status

REQUEST_RESERVE_USD = Decimal("0.05")  # Conservative estimate, NOT a provider-side cap.
MAX_NEW_REQUESTS = 17


class RequestBudgetExhausted(Exception):
    pass


def inspect_audio(path):
    path = Path(path)
    if not path.is_file() or not 0 < path.stat().st_size <= MAX_BYTES:
        raise ValueError("Invalid preview size")
    try:
        result = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_name,codec_type,sample_rate,channels",
             "-of", "json", str(path)], capture_output=True, timeout=15, check=True,
        )
        payload = json.loads(result.stdout)
        streams = payload.get("streams", [])
        duration = float(payload["format"]["duration"])
        if (len(streams) != 1 or streams[0].get("codec_name") != "mp3"
                or streams[0].get("codec_type") != "audio"
                or not math.isfinite(duration) or not 0.25 <= duration <= 120):
            raise ValueError("Invalid preview media")
        subprocess.run(["ffmpeg", "-v", "error", "-xerror", "-i", str(path), "-f", "null", "-"],
                       capture_output=True, timeout=20, check=True)
    except (subprocess.SubprocessError, KeyError, TypeError, json.JSONDecodeError) as exc:
        raise ValueError("Preview decoding failed") from exc
    return {"duration_seconds": round(duration, 3), "bytes": path.stat().st_size,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "sample_rate": int(streams[0]["sample_rate"]), "channels": streams[0]["channels"]}


def _safe_error(exc):
    if isinstance(exc, httpx.HTTPStatusError):
        return "HTTP_" + str(exc.response.status_code)
    return type(exc).__name__


def prepare_catalog(directory, client, key, *, run_id, max_requests=0):
    if not isinstance(run_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", run_id):
        raise ValueError("Invalid run ID")
    if type(max_requests) is not int or not 0 <= max_requests <= MAX_NEW_REQUESTS:
        raise ValueError("Invalid request budget")
    if max_requests and not key:
        raise ValueError("Missing Comet API key")
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        raise ValueError("FFmpeg and ffprobe required before paid generation")
    root = Path(directory)
    root.mkdir(parents=True, exist_ok=True)
    with disk_lock(root / "catalog.lock"):
        journal = root / ("catalog-" + run_id + ".json")
        report = json.loads(journal.read_text()) if journal.exists() else {
            "run_id": run_id, "request_limit": max_requests, "requests_reserved": 0,
            "reserve_per_request_usd": str(REQUEST_RESERVE_USD), "voices": [],
        }
        if max_requests > report["request_limit"]:
            if report["request_limit"] == 0 and report["requests_reserved"] == 0:
                report["request_limit"] = max_requests
            else:
                raise ValueError("Existing run budget cannot be increased")
        report.update(sample_text=SAMPLE, language="ru", model="eleven_v4",
                      gender_grouping="provisional_until_listening", quality="owner_listening_required",
                      billing_note="Operational reserve is an estimate, not a provider charge or spend cap.")
        report["voices"] = []

        def reserve():
            if report.get("billing_guard"):
                raise RequestBudgetExhausted()
            if report["requests_reserved"] >= report["request_limit"]:
                raise RequestBudgetExhausted()
            report["requests_reserved"] += 1
            report["reserved_estimate_usd"] = str(REQUEST_RESERVE_USD * report["requests_reserved"])
            write_json(journal, report)  # Persist BEFORE a potentially billable request.

        for voice in CATALOG_VOICES:
            stem = preview_key(voice, SAMPLE, INSTRUCTIONS)
            receipt = root / (stem + ".task.json")
            row = {"voice_id": voice.voice_id, "gender": voice.gender, "approved": voice.approved,
                   "state": "not_generated", "provider_cost_usd": None, "billing_state": "not_reported",
                   "sample_file": stem + ".mp3", "task_id": None}
            media = {}
            def validate(path):
                media.update(inspect_audio(path))
            try:
                path = prepare_comet_preview(root, client, key, voice.voice_id,
                                             confirm=bool(max_requests), before_submit=reserve,
                                             validate_audio=validate)
                if path:
                    row.update(media)
                    row["state"] = "ready"
            except RequestBudgetExhausted:
                row["state"] = "budget_exhausted"
            except Exception as exc:
                row.update(state="needs_recovery", error=_safe_error(exc))
            if receipt.exists():
                try:
                    metadata = json.loads(receipt.read_text())
                    if not isinstance(metadata, dict):
                        raise ValueError("Invalid receipt object")
                    row["task_id"] = metadata.get("id")
                    if (row["state"] == "ready" and key and row["task_id"]
                            and "provider_cost_usd" not in metadata and not metadata.get("billing_checked_at")):
                        # Free task lookup also attempts reconciliation of legacy cached samples.
                        billing = {}
                        try:
                            comet_eleven_status(client, key, row["task_id"], metadata=billing)
                        except Exception as exc:
                            row["billing_lookup_error"] = _safe_error(exc)
                        if billing:
                            metadata.update(billing)
                        metadata["billing_checked_at"] = datetime.now(timezone.utc).isoformat()
                        write_json(receipt, metadata)
                    cost = metadata.get("provider_cost_usd")
                    if cost is not None:
                        row.update(provider_cost_usd=cost, billing_state="provider_reported")
                        if Decimal(str(cost)) > REQUEST_RESERVE_USD:
                            report["billing_guard"] = "reported_charge_exceeds_reserve"
                except (ValueError, TypeError):
                    row.update(state="needs_reconciliation", error="InvalidReceipt")
            report["voices"].append(row)
            report["ready"] = sum(v["state"] == "ready" for v in report["voices"])
            report["reserved_estimate_usd"] = str(REQUEST_RESERVE_USD * report["requests_reserved"])
            write_json(journal, report)
            logging.getLogger(__name__).info("VOICE_CATALOG_SAMPLE voice=%s state=%s duration=%s task=%s cost_usd=%s",
                voice.voice_id, row["state"], row.get("duration_seconds"), row.get("task_id"), row["provider_cost_usd"])
        return report


def build_bundle(directory, report):
    root = Path(directory)
    target = root / ("catalog-" + report["run_id"] + ".zip")
    temporary = target.with_suffix(".zip.tmp")
    form = io.StringIO()
    writer = csv.writer(form)
    writer.writerow(["group_provisional", "voice", "naturalness_1_5", "accent_1_5", "pronunciation_1_5", "gender_confirmed", "approve", "notes"])
    with zipfile.ZipFile(temporary, "w", zipfile.ZIP_DEFLATED) as archive:
        for row in report["voices"]:
            writer.writerow([row["gender"], row["voice_id"], "", "", "", "", "", ""])
            if row["state"] == "ready":
                path = root / row["sample_file"]
                if hashlib.sha256(path.read_bytes()).hexdigest() != row["sha256"]:
                    raise ValueError("Preview changed after validation")
                archive.write(path, row["gender"] + "/" + row["voice_id"] + ".mp3")
        archive.writestr("manifest.json", json.dumps(report, ensure_ascii=False, indent=2))
        archive.writestr("listening.csv", form.getvalue().encode("utf-8-sig"))
        archive.writestr("README.txt", (
            "NEYRONIX — сравнение русских голосов Eleven v4\n"
            "Группы male/female предварительные; подтвердите пол при прослушивании.\n"
            "Одинаковый текст у всех голосов. Maya, James, Bernard одобрены ранее.\n"
            "Оцените естественность, отсутствие акцента и ударения от 1 до 5 (5 — лучше).\n"
            "Отметьте одобрение и услышанные особенности в listening.csv. Новые голоса закрыты от публикации.\n"
            "Фактическая стоимость не равна резервной оценке. null означает: провайдер не сообщил списание.\n"
        ))
    temporary.replace(target)
    return target
