"""NEYRONIX pricing policy. Pure calculations; no wallet or provider side effects.

This module intentionally does not change legacy balances or subscriptions.
Enable wallet migration only after balances and top-up conversion are audited.
"""
from decimal import Decimal, ROUND_CEILING

CREDITS_PER_USD = Decimal("100")
RETAIL_MULTIPLIER = Decimal("2.00")  # legacy minimum, never overrides margin floor
TARGET_MARGIN = Decimal("0.60")
MIN_MARGIN = Decimal("0.45")
COST_STRESS = Decimal("0.15")
PAYMENT_RESERVE = Decimal("0.05")
SETTLEMENT_RUB_PER_USD = Decimal("100")
CREDIT_QUANTUM = Decimal("5")
CREDIT_PACKAGES = (("small", 1000, 990), ("mid", 3000, 2790), ("big", 7000, 6290))


def retail_credits(provider_cost_usd, *, multiplier=RETAIL_MULTIPLIER):
    """Final customer-facing price; provider cost must remain server-side."""
    cost = Decimal(str(provider_cost_usd))
    rate = Decimal(str(multiplier))
    if not cost.is_finite() or cost < 0:
        raise ValueError("Invalid provider cost")
    if not rate.is_finite() or rate < 1:
        raise ValueError("Invalid retail multiplier")
    if cost == 0:
        return Decimal("0.0")
    # Price against the cheapest paid credit, not its nominal RUB value.
    net_credit_rub = min(Decimal(rub) / Decimal(credits)
                         for _, credits, rub in CREDIT_PACKAGES) * (1 - PAYMENT_RESERVE)
    baseline = cost * SETTLEMENT_RUB_PER_USD / (net_credit_rub * (1 - TARGET_MARGIN))
    stressed = cost * (1 + COST_STRESS) * SETTLEMENT_RUB_PER_USD / (net_credit_rub * (1 - MIN_MARGIN))
    raw = max(cost * rate * CREDITS_PER_USD, baseline, stressed)
    return (raw / CREDIT_QUANTUM).to_integral_value(rounding=ROUND_CEILING) * CREDIT_QUANTUM


def credits_from_usd(usd):
    """Top-up USD equivalent; settlement and exchange rates handled separately."""
    amount = Decimal(str(usd))
    if not amount.is_finite() or amount < 0:
        raise ValueError("Invalid top-up amount")
    return amount * CREDITS_PER_USD


def public_quote(*, model, mode, duration=None, provider_cost_usd):
    """Safe payload for user-facing UI: never include wholesale pricing."""
    quote = {"model": str(model), "mode": str(mode),
             "price_credits": str(retail_credits(provider_cost_usd))}
    if duration is not None:
        quote["duration_seconds"] = int(duration)
    return quote
