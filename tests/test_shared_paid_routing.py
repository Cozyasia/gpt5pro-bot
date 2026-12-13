import os
import unittest
from unittest.mock import patch
from app.db import Database
from app.models import User, AccountIdentity, GenerationTask, TaskState
from app.services.credits import CreditService, InsufficientCredits
from app.services.tasks import TaskService
from app.services.shared_wallet import reserve_paid, reserve_owner_pilot, queue_owner_task, get_intent, WalletUnavailable
from app.workers.tasks import _persist_and_settle, _settle_failure

class SharedPaidTests(unittest.TestCase):
    def setUp(self):
        self.db=Database("sqlite:///:memory:")
        self.db.create_all()
        self.addCleanup(self.db.dispose)
        with self.db.session() as s:
            s.add(User(id=1))
            s.flush()
            s.add(AccountIdentity(user_id=1,provider="telegram",subject="42"))
        self.env=patch.dict(os.environ,{"WEB_SHARED_WALLET_WRITE_ENABLED":"1","WEB_DURABLE_MEDIA_ENABLED":"0"})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.states={}
        self.balance=100
        self.calls=[]
        self.remote=patch("app.services.shared_wallet.call_transaction",side_effect=self.rpc)
        self.remote.start()
        self.addCleanup(self.remote.stop)
    def rpc(self,token,p):
        if p["op"]=="health": return {"writes_enabled":True}
        job=p["job"]
        op=p["op"]
        self.calls.append(op)
        old=self.states.get(job)
        if op=="reserve":
            if old:return {"state":old}
            if p["credits"]>self.balance:return {"state":"insufficient"}
            self.states[job]="reserved"
        elif op=="capture" and old=="reserved":
            self.balance-=p["credits"]
            self.states[job]="charged"
        elif op=="release" and old=="reserved":
            self.states[job]="released"
        return {"state":self.states.get(job,"missing")}
    def task(self,key="a"):
        return TaskService(self.db).create_task(1,"image",{},key)
    def test_paid_capture_and_no_local_double_debit(self):
        task=self.task()
        self.assertTrue(reserve_owner_pilot(self.db,1,"token",task.id,25,False))
        self.assertTrue(reserve_paid(self.db,1,"token",task.id,25,False))
        queue_owner_task(self.db,task.id,1)
        claimed=TaskService(self.db).claim(task.id)
        _persist_and_settle(self.db,claimed,{"url":"test"},"test-provider")
        _persist_and_settle(self.db,claimed,{"url":"test"},"test-provider")
        self.assertEqual(self.balance,75)
        self.assertEqual(get_intent(self.db,task.id).state,"charged")
        self.assertEqual(CreditService(self.db).balance(1),0)
        rows=CreditService(self.db).ledger(1)
        self.assertEqual([(x.kind,x.amount) for x in rows],[("generation_shared",0)])
    def test_provider_failure_releases(self):
        task=self.task()
        reserve_paid(self.db,1,"token",task.id,25,False)
        queue_owner_task(self.db,task.id,1)
        TaskService(self.db).claim(task.id)
        _settle_failure(self.db,task.id,"provider failed","test")
        self.assertEqual(self.balance,100)
        self.assertEqual(get_intent(self.db,task.id).state,"released")
    def test_insufficient_remote_no_fallback(self):
        task=self.task()
        self.balance=0
        with self.assertRaises(InsufficientCredits): reserve_paid(self.db,1,"token",task.id,25,False)
        self.assertEqual(TaskService(self.db).get_task(task.id).state,TaskState.DRAFT)
        with self.assertRaises(ValueError): CreditService(self.db).reserve(1,task.id,25)
    def test_local_balance_or_disabled_gate(self):
        task=self.task()
        with patch.dict(os.environ,{"WEB_SHARED_WALLET_WRITE_ENABLED":"0"}):
            CreditService(self.db).ensure_welcome(1)
        with self.assertRaises(WalletUnavailable): reserve_paid(self.db,1,"token",task.id,25,False)
        self.assertEqual(self.calls,[])
        with patch.dict(os.environ,{"WEB_SHARED_WALLET_WRITE_ENABLED":"0"}):
            self.assertFalse(reserve_paid(self.db,1,"token",task.id,25,False))
        self.assertEqual(CreditService(self.db).balance(1),100)
