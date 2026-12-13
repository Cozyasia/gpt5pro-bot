import unittest
from app.db import Database
from app.models import User, GenerationTask, TaskState
from app.services.tasks import TaskService
from app.services.credits import CreditService
from app.services.test_credit_refund import refund_test_credit

class RefundTests(unittest.TestCase):
    def setUp(self):
        self.db=Database("sqlite:///:memory:")
        self.db.create_all()
        with self.db.session() as s:
            user=User()
            s.add(user)
            s.flush()
            self.uid=user.id
        self.credit=CreditService(self.db)
        self.credit.add_credits(self.uid,100,"test:balance")
        self.tasks=TaskService(self.db)
    def tearDown(self):
        self.db.dispose()
    def task(self,key,credits):
        task=self.tasks.create_task(self.uid,"text",{"prompt":"test"},key)
        reserve=self.credit.reserve(self.uid,task.id,credits)
        self.credit.capture(reserve.id)
        with self.db.session() as s:
            s.get(GenerationTask,task.id).state=TaskState.COMPLETED
        return task.id
    def test_exact_refund_idempotent(self):
        tid=self.task("one",1)
        self.assertEqual(self.credit.balance(self.uid),99)
        self.assertEqual(refund_test_credit(self.db,tid),"refunded")
        self.assertEqual(refund_test_credit(self.db,tid),"already_refunded")
        self.assertEqual(self.credit.balance(self.uid),100)
        self.assertEqual(self.credit.reservation_for_task(tid).state.value,"refunded")
    def test_other_amount_not_refunded(self):
        tid=self.task("two",2)
        with self.assertRaises(ValueError):
            refund_test_credit(self.db,tid)
        self.assertEqual(self.credit.balance(self.uid),98)
