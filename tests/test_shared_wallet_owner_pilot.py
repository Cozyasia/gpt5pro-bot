import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch
from app.db import Database
from app.models import User, AccountIdentity, GenerationTask, TaskState, utcnow
from app.services.tasks import TaskService
from app.services.credits import CreditService
from app.services import shared_wallet as wallet
from app.workers import tasks as worker
from app.providers.base import ProviderResult,ProviderCapabilities

class OwnerPilotTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.db=Database("sqlite:///"+str(Path(self.tmp.name)/"test.db"))
        self.db.create_all()
        with self.db.session() as s:
            user=User()
            s.add(user)
            s.flush()
            self.uid=user.id
            s.add(AccountIdentity(user_id=self.uid,provider="telegram",subject="777"))
        CreditService(self.db).add_credits(self.uid,100,"test:balance")
        self.tasks=TaskService(self.db)
        self.task=self.tasks.create_task(self.uid,"text",{"prompt":"test"},"job")
        self.remote={}
        self.calls=[]
    def tearDown(self):
        self.db.dispose()
        self.tmp.cleanup()
    def fake(self,uid,token,op,task,credits,attempt=0):
        self.assertEqual((uid,credits),(777,0))
        self.calls.append((op,task))
        if op=="reserve":
            self.remote.setdefault(task,"reserved")
        elif op=="capture":
            self.remote[task]="charged"
        elif op=="release":
            self.remote[task]="released"
        return self.remote[task]
    def prepare(self):
        with patch.object(wallet,"pilot_enabled",return_value=True),patch.object(wallet,"has_owner_unlimited",return_value=True),patch.object(wallet,"transaction_for_identity",side_effect=self.fake):
            self.assertTrue(wallet.reserve_owner_pilot(self.db,self.uid,"test",self.task.id,0,True))
            self.assertFalse(self.tasks.discard_unreserved_draft(self.task.id))
            self.assertEqual(wallet.queue_owner_task(self.db,self.task.id,self.uid).state,TaskState.QUEUED)
            self.assertEqual(wallet.queue_owner_task(self.db,self.task.id,self.uid).state,TaskState.QUEUED)
    def age(self):
        with self.db.session() as s:
            s.get(GenerationTask,self.task.id).updated_at=utcnow()-timedelta(minutes=30)
    def test_owner_only_and_paid_unchanged(self):
        with patch.object(wallet,"pilot_enabled",return_value=True),patch.object(wallet,"has_owner_unlimited",return_value=False):
            self.assertFalse(wallet.reserve_owner_pilot(self.db,self.uid,"test",self.task.id,0,True))
            self.assertFalse(wallet.reserve_owner_pilot(self.db,self.uid,"test",self.task.id,10,False))
        self.assertIsNone(wallet.get_intent(self.db,self.task.id))
    def test_success_recovery_without_repeating_provider(self):
        self.prepare()
        class Provider:
            calls=0
            def capabilities(self): return ProviderCapabilities(frozenset({"text"}),"fake")
            def create(self,request):
                self.calls+=1
                return ProviderResult({"text":"finished"})
        provider=Provider()
        def ambiguous(*args,**kw):
            self.fake(*args,**kw)
            raise wallet.WalletUnavailable("response lost")
        with patch.object(wallet,"transaction_for_identity",side_effect=ambiguous),patch.object(worker,"durable_enabled",return_value=False):
            worker.run_generation_task(self.task.id,self.db,{"text":provider})
        self.assertEqual(self.tasks.get_task(self.task.id).state,TaskState.RUNNING)
        self.assertEqual(self.remote[self.task.id],"charged")
        self.age()
        with patch.object(wallet,"transaction_for_identity",side_effect=self.fake),patch.object(worker,"durable_enabled",return_value=False):
            worker.run_generation_task(self.task.id,self.db,{"text":provider},True)
        self.assertEqual(provider.calls,1)
        self.assertEqual(self.tasks.get_task(self.task.id).result,{"text":"finished"})
        self.assertEqual(self.tasks.get_task(self.task.id).state,TaskState.COMPLETED)
        self.assertEqual(CreditService(self.db).balance(self.uid),100)
        self.assertEqual(wallet.get_intent(self.db,self.task.id).state,"charged")
    def test_failure_recovery(self):
        self.prepare()
        class Provider:
            calls=0
            def capabilities(self): return ProviderCapabilities(frozenset({"text"}),"fake")
            def create(self,request):
                self.calls+=1
                raise ValueError("provider failed")
        provider=Provider()
        with patch.object(wallet,"transaction_for_identity",side_effect=wallet.WalletUnavailable("offline")):
            worker.run_generation_task(self.task.id,self.db,{"text":provider})
        self.assertEqual(self.tasks.get_task(self.task.id).state,TaskState.RUNNING)
        self.age()
        with patch.object(wallet,"transaction_for_identity",side_effect=self.fake):
            worker.run_generation_task(self.task.id,self.db,{"text":provider},True)
        self.assertEqual(provider.calls,1)
        self.assertEqual(self.tasks.get_task(self.task.id).state,TaskState.RETRYABLE)
        self.assertEqual(wallet.get_intent(self.db,self.task.id).state,"released")
        self.assertEqual(CreditService(self.db).balance(self.uid),100)

if __name__=="__main__":
    unittest.main()
