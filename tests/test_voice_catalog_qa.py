"""Real MP3s and real HTTP adapter semantics, without paid network calls."""
import importlib
import json
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import pytest


def qa_module():
    assert importlib.util.find_spec("neyrobot_prod.voice_catalog_qa") is not None, "catalogue runner missing"
    return importlib.import_module("neyrobot_prod.voice_catalog_qa")


@pytest.fixture
def mp3(tmp_path):
    audio = tmp_path / "fixture.mp3"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=1", "-y", str(audio)], check=True)
    return audio.read_bytes()


def transport(mp3, *, fail_submit=False):
    submissions = []
    def handle(request):
        if request.method == "POST":
            assert request.url == "https://api.cometapi.com/runwayml/v1/text_to_speech"
            body = json.loads(request.content)
            assert body["languageCode"] == "ru"
            assert body["model"] == "eleven_v4"
            submissions.append(body["voice"]["presetId"])
            if fail_submit:
                raise httpx.ReadTimeout("uncertain", request=request)
            return httpx.Response(200, json={"id": "task-" + submissions[-1]})
        if request.url.host == "api.cometapi.com":
            return httpx.Response(200, json={"status": "SUCCEEDED", "output": ["https://dnznrvs05pmza.cloudfront.net/sample.mp3"]})
        assert request.url.host == "dnznrvs05pmza.cloudfront.net"
        assert "authorization" not in request.headers
        return httpx.Response(200, content=mp3, headers={"content-type": "audio/mpeg"})
    return httpx.MockTransport(handle), submissions


def test_run_budget_survives_restart_and_bundle_has_gender_folders(tmp_path, mp3):
    qa = qa_module()
    wire, submissions = transport(mp3)
    with httpx.Client(transport=wire) as client:
        first = qa.prepare_catalog(tmp_path / "cache", client, "key", run_id="test", max_requests=2)
        assert first["ready"] == 2
        assert first["requests_reserved"] == 2
        assert first["reserved_estimate_usd"] == "0.10"
        assert all(v["provider_cost_usd"] is None for v in first["voices"])
        second = qa.prepare_catalog(tmp_path / "cache", client, "key", run_id="test", max_requests=2)
    assert second["ready"] == 2
    assert len(submissions) == 2
    import zipfile
    with zipfile.ZipFile(qa.build_bundle(tmp_path / "cache", second)) as archive:
        assert {"female/Maya.mp3", "male/James.mp3", "manifest.json", "listening.csv"} <= set(archive.namelist())
        assert "key" not in archive.read("manifest.json").decode()


def test_uncertain_task_never_resubmitted_by_another_run(tmp_path, mp3):
    qa = qa_module()
    wire, submissions = transport(mp3, fail_submit=True)
    with httpx.Client(transport=wire) as client:
        qa.prepare_catalog(tmp_path, client, "key", run_id="first", max_requests=1)
        qa.prepare_catalog(tmp_path, client, "key", run_id="second", max_requests=0)
    assert submissions == ["Maya"]
    assert json.loads(next(tmp_path.glob("*.task.json")).read_text())["id"] is None


def test_concurrent_preview_callers_only_pay_once(tmp_path, mp3):
    from neyrobot_prod.comet_voice_preview import prepare_comet_preview
    wire, submissions = transport(mp3)
    with httpx.Client(transport=wire) as client, ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(prepare_comet_preview, tmp_path, client, "key", "Maya", confirm=True) for _ in range(2)]
        assert futures[0].result().read_bytes() == mp3
        assert futures[1].result().read_bytes() == mp3
    assert submissions == ["Maya"]


def test_fake_mp3_header_does_not_pass_media_acceptance(tmp_path):
    qa = qa_module()
    fake = tmp_path / "fake.mp3"
    fake.write_bytes(b"ID3not-an-audio-file")
    with pytest.raises(ValueError):
        qa.inspect_audio(fake)


def test_listen_does_not_submit_and_missing_key_does_not_reserve_budget(tmp_path):
    qa = qa_module()
    with httpx.Client(transport=httpx.MockTransport(lambda r: pytest.fail("unexpected network"))) as client:
        assert qa.prepare_catalog(tmp_path, client, "", run_id="listen", max_requests=0)["ready"] == 0
        with pytest.raises(ValueError):
            qa.prepare_catalog(tmp_path, client, "", run_id="paid", max_requests=17)
    assert not list(tmp_path.glob("*.task.json"))


def test_budget_cannot_be_increased_for_existing_run(tmp_path, mp3):
    qa = qa_module()
    wire, submissions = transport(mp3)
    with httpx.Client(transport=wire) as client:
        qa.prepare_catalog(tmp_path, client, "key", run_id="fixed", max_requests=1)
        with pytest.raises(ValueError):
            qa.prepare_catalog(tmp_path, client, "key", run_id="fixed", max_requests=17)
    assert len(submissions) == 1


def test_free_listen_does_not_disable_later_explicit_generation(tmp_path, mp3):
    qa = qa_module()
    wire, submissions = transport(mp3)
    with httpx.Client(transport=wire) as client:
        qa.prepare_catalog(tmp_path, client, "", run_id="listen-first", max_requests=0)
        result = qa.prepare_catalog(tmp_path, client, "key", run_id="listen-first", max_requests=1)
    assert result["ready"] == 1
    assert submissions == ["Maya"]


def test_corrupt_cache_recovers_same_paid_task_without_submission(tmp_path, mp3):
    qa = qa_module()
    wire, submissions = transport(mp3)
    with httpx.Client(transport=wire) as client:
        first = qa.prepare_catalog(tmp_path, client, "key", run_id="recover", max_requests=1)
        (tmp_path / first["voices"][0]["sample_file"]).write_bytes(b"ID3broken")
        recovered = qa.prepare_catalog(tmp_path, client, "key", run_id="recover", max_requests=0)
    assert recovered["ready"] == 1
    assert recovered["voices"][0]["state"] == "ready"
    assert submissions == ["Maya"]


def test_valid_json_wrong_receipt_shape_does_not_abort_other_voices(tmp_path):
    qa = qa_module()
    from neyrobot_prod.voice_catalog import CATALOG_VOICES, preview_key
    from neyrobot_prod.voice_quality_test import SAMPLE, INSTRUCTIONS
    stem = preview_key(CATALOG_VOICES[0], SAMPLE, INSTRUCTIONS)
    (tmp_path / (stem + ".task.json")).write_text("[]")
    report = qa.prepare_catalog(tmp_path, None, "", run_id="badreceipt", max_requests=0)
    assert len(report["voices"]) == 20
    assert report["voices"][0]["state"] == "needs_reconciliation"


def test_reported_cost_over_reserve_stops_further_paid_requests(tmp_path, mp3):
    qa = qa_module()
    wire, submissions = transport(mp3)
    def expensive(request):
        response = wire.handle_request(request)
        if request.method == "GET" and request.url.host == "api.cometapi.com":
            payload = json.loads(response.content)
            payload["cost_usd"] = "10.00"
            return httpx.Response(200, json=payload)
        return response
    with httpx.Client(transport=httpx.MockTransport(expensive)) as client:
        report = qa.prepare_catalog(tmp_path, client, "key", run_id="overrun", max_requests=17)
    assert submissions == ["Maya"]
    assert report["billing_guard"] == "reported_charge_exceeds_reserve"
    assert report["voices"][0]["provider_cost_usd"] == "10.00"


@pytest.mark.parametrize("run_id,budget", [("../escape", 1), ("test", -1), ("test", 18), ("test", True)])
def test_invalid_run_or_budget_rejected(tmp_path, run_id, budget):
    qa = qa_module()
    with pytest.raises(ValueError):
        qa.prepare_catalog(tmp_path, None, "key", run_id=run_id, max_requests=budget)
