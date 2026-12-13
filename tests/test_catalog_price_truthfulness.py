import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from app.services.model_catalog import get_model_definition
from app.api.routes.catalog import truthful_price

class CatalogPriceTests(unittest.TestCase):
    def test_suno_uses_runtime_price(self):
        p=SimpleNamespace(available=True,client=SimpleNamespace(model="chirp-bluejay"),estimate_cost=lambda r:SimpleNamespace(credits=55))
        with patch("app.services.unified_tariffs.effective_price",return_value=60):
            item=get_model_definition("suno-music").public({"audio":p})
        self.assertEqual(item["credits"],60)
        self.assertEqual(item["provider_model"],"chirp-bluejay")
    def test_video_uses_quote_not_legacy_flat(self):
        self.assertIsNone(truthful_price({"kind":"video","credits":45,"web_enabled":True})["credits"])
        self.assertIsNone(truthful_price({"kind":"image","credits":10,"web_enabled":False})["credits"])
        self.assertEqual(truthful_price({"kind":"image","credits":25,"web_enabled":True})["credits"],25)
    def test_unavailable_native_model_has_no_price(self):
        self.assertIsNone(get_model_definition("openai-images").public({})["credits"])
        self.assertFalse(get_model_definition("openai-images").public({})["web_enabled"])
