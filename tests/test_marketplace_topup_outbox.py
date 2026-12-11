import pytest

from neyrobot_prod.payments import (
    _mark_marketplace_topup_paid,
    _marketplace_topup_row,
    register_marketplace_topup,
    set_marketplace_topup_message,
)


def test_marketplace_payment_outbox_is_durable_and_rejects_conflicting_reuse(tmp_path):
    db_path = str(tmp_path / "bot-payments.sqlite3")
    register_marketplace_topup(
        db_path,
        payment_id="yoo-marketplace-1",
        user_id=7654321,
        chat_id=7654321,
        credits=1000,
        amount_rub=990,
    )
    set_marketplace_topup_message(db_path, "yoo-marketplace-1", 88)
    before_payment = _marketplace_topup_row(db_path, "yoo-marketplace-1")

    assert before_payment is not None
    assert before_payment["status"] == "awaiting_payment"
    assert before_payment["message_id"] == 88

    _mark_marketplace_topup_paid(db_path, "yoo-marketplace-1")
    paid = _marketplace_topup_row(db_path, "yoo-marketplace-1")
    assert paid["status"] == "paid_pending_delivery"

    with pytest.raises(ValueError, match="conflicting terms"):
        register_marketplace_topup(
            db_path,
            payment_id="yoo-marketplace-1",
            user_id=7654321,
            chat_id=7654321,
            credits=3000,
            amount_rub=2790,
        )
