import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from neyrobot_prod import heygen_talking_avatar as avatar

def test_kling_entry_routes_to_portrait_upload():
    query = SimpleNamespace(answer=AsyncMock(), message=SimpleNamespace(reply_text=AsyncMock()))
    update = SimpleNamespace(callback_query=query)
    context = SimpleNamespace()
    handler = AsyncMock()
    with patch.object(avatar, "_runtime", return_value=SimpleNamespace(_handle_avatar_upload_choice=handler)):
        asyncio.run(avatar._delegate_to_legacy_avatar(update, context))
    query.answer.assert_awaited_once()
    handler.assert_awaited_once_with(update, context, query, prefix="fun")
