from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
import pytest
from neyrobot_prod.voice_studio_handler import run_voice_studio

@pytest.mark.asyncio
@pytest.mark.parametrize("uid,args,enabled,budget", [
    (2, ["confirm", "4"], "1", None),
    (1, ["confirm", "4"], "0", None),
    (1, ["confirm", "13"], "1", None),
    (1, [], "1", None),
    (1, ["listen"], "1", 0),
    (1, ["confirm", "4"], "1", 4),
])
async def test_command_gates(uid, args, enabled, budget):
    msg = SimpleNamespace(reply_text=AsyncMock(), reply_audio=AsyncMock())
    update = SimpleNamespace(effective_message=msg, effective_user=SimpleNamespace(id=uid))
    with patch.dict("os.environ", {"NEYRONIX_VOICE_QA_ENABLED": enabled}), patch(
        "neyrobot_prod.voice_studio_handler.asyncio.to_thread", new_callable=AsyncMock
    ) as worker:
        worker.return_value = {}
        await run_voice_studio(update, SimpleNamespace(args=args), 1)
        if budget is None:
            worker.assert_not_called()
        else:
            assert worker.await_args.args[1] == budget
        msg.reply_text.assert_awaited()
        msg.reply_audio.assert_not_called()
