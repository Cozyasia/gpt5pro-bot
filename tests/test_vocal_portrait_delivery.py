import ast
import asyncio
import contextlib
import logging
from pathlib import Path
import unittest


class TelegramError(Exception):
    pass


class Message:
    def __init__(self, fail_at=None):
        self.fail_at = fail_at
        self.photos = []
        self.texts = []

    async def reply_photo(self, **kwargs):
        if len(self.photos) == self.fail_at:
            raise TelegramError("upload timeout")
        self.photos.append(kwargs)

    async def reply_text(self, text, **kwargs):
        self.texts.append((text, kwargs))


def load_helpers():
    source = (Path(__file__).resolve().parents[1] / "main.py").read_text()
    tree = ast.parse(source)
    names = {"_vocal_portrait_preview_bytes", "_deliver_vocal_portrait_review"}
    nodes = [node for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
             and node.name in names]
    ns = dict(asyncio=asyncio, contextlib=contextlib, Image=None, TelegramError=TelegramError,
              log=logging.getLogger("test"), InputFile=lambda data, filename: (data, filename),
              InlineKeyboardButton=lambda text, callback_data: (text, callback_data),
              InlineKeyboardMarkup=lambda rows: rows)
    exec(compile(ast.Module(body=nodes, type_ignores=[]), "main.py", "exec"), ns)
    return ns["_deliver_vocal_portrait_review"]


class DeliveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_timeout_keeps_views_and_allows_delivery_retry(self):
        deliver = load_helpers()
        review = {"token": "abcdef123456", "views": {"front": b"f", "profile": b"p", "body": b"b"}}
        failed = Message(fail_at=1)
        self.assertFalse(await deliver(failed, review))
        self.assertEqual(len(failed.photos), 1)
        self.assertIn("vportrait:retry:abcdef123456", str(failed.texts))
        retry = Message()
        self.assertTrue(await deliver(retry, review))
        self.assertEqual([p["photo"][0] for p in retry.photos], [b"f", b"p", b"b"])
        self.assertTrue(all(p["write_timeout"] == 120 for p in retry.photos))
        self.assertIn("vportrait:approve:abcdef123456", str(retry.photos[-1]["reply_markup"]))
