import asyncio
import importlib
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest


def module():
    assert importlib.util.find_spec("neyrobot_prod.voice_catalog_handler") is not None, "owner batch delivery missing"
    return importlib.import_module("neyrobot_prod.voice_catalog_handler")


@pytest.mark.parametrize("uid,args,enabled", [(2, ["confirm", "17"], "1"), (1, ["confirm", "18"], "1"), (1, ["confirm", "17"], "0")])
def test_owner_and_request_gates(tmp_path, uid, args, enabled):
    handler = module()
    msg = SimpleNamespace(reply_text=AsyncMock())
    update = SimpleNamespace(effective_message=msg, effective_user=SimpleNamespace(id=uid), effective_chat=SimpleNamespace(id=uid))
    with patch.dict("os.environ", {"NEYRONIX_VOICE_QA_ENABLED": enabled}), patch.object(handler, "execute_catalog", new_callable=AsyncMock) as execute:
        asyncio.run(handler.run_catalog_command(update, SimpleNamespace(args=args, bot=None), 1))
    execute.assert_not_called()
    msg.reply_text.assert_awaited()


def test_startup_default_does_not_wrap_post_init():
    handler = module()
    app = SimpleNamespace(post_init=None, bot_data={})
    with patch.dict("os.environ", {"NEYRONIX_VOICE_QA_RUN_ID": ""}):
        handler.install_startup(app, 1)
    assert app.post_init is None


def test_delivery_claim_survives_uncertain_telegram_response(tmp_path):
    handler = module()
    report = {"run_id": "qa", "ready": 1, "voices": [{"voice_id": "Maya", "gender": "female", "state": "ready", "sample_file": "sample.mp3", "duration_seconds": 1}], "requests_reserved": 0, "reserved_estimate_usd": "0.00"}
    (tmp_path / "sample.mp3").write_bytes(b"ID3sample")
    (tmp_path / "pack.zip").write_bytes(b"zip")
    delivered = SimpleNamespace(message_id=12)
    bot = SimpleNamespace(send_message=AsyncMock(return_value=delivered), send_audio=AsyncMock(side_effect=RuntimeError("uncertain")), send_document=AsyncMock(return_value=delivered))
    with patch.object(handler, "build_bundle", return_value=tmp_path / "pack.zip"):
        asyncio.run(handler.deliver_catalog(bot, 1, tmp_path, report, redeliver=False))
        asyncio.run(handler.deliver_catalog(bot, 1, tmp_path, report, redeliver=False))
    assert bot.send_audio.await_count == 1
    assert bot.send_document.await_count == 1


def test_definite_telegram_rate_limit_is_retried_without_recreating_audio(tmp_path):
    from telegram.error import RetryAfter
    handler = module()
    delivered = SimpleNamespace(message_id=12)
    report = {"run_id": "rate", "ready": 1, "voices": [{"voice_id": "Maya", "gender": "female", "state": "ready", "sample_file": "sample.mp3", "duration_seconds": 1}], "requests_reserved": 0, "reserved_estimate_usd": "0.00"}
    (tmp_path / "sample.mp3").write_bytes(b"ID3sample")
    (tmp_path / "pack.zip").write_bytes(b"zip")
    bot = SimpleNamespace(send_message=AsyncMock(return_value=delivered), send_audio=AsyncMock(side_effect=[RetryAfter(1), delivered]), send_document=AsyncMock(return_value=delivered))
    with patch.object(handler, "build_bundle", return_value=tmp_path / "pack.zip"), patch.object(handler.asyncio, "sleep", new_callable=AsyncMock):
        state = asyncio.run(handler.deliver_catalog(bot, 1, tmp_path, report))
    assert state["audio:Maya"]["state"] == "sent"
    assert bot.send_audio.await_count == 2
    assert bot.send_document.await_count == 1
