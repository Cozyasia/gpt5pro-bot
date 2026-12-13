import unittest
from unittest.mock import patch
from app.services import telegram_entitlements as ent

class PilotScopeTests(unittest.TestCase):
    def test_support_separate_from_owner(self):
        with patch.object(ent,"account_entitlement",return_value={"unlimited":True,"pilot":True,"owner":False}):
            self.assertTrue(ent.has_pilot_unlimited(None,1,"token"))
            self.assertFalse(ent.has_owner_unlimited(None,1,"token"))
        with patch.object(ent,"account_entitlement",return_value={"unlimited":True,"pilot":False,"owner":False}):
            self.assertFalse(ent.has_pilot_unlimited(None,1,"token"))
        with patch.object(ent,"account_entitlement",return_value={"unlimited":False,"pilot":True,"owner":False}):
            self.assertFalse(ent.has_pilot_unlimited(None,1,"token"))
