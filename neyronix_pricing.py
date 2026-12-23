"""NEYRONIX pricing policy. Pure calculations; no wallet or provider side effects.

This module intentionally does not change legacy balances or subscriptions.
Enable wallet migration only after balances and top-up conversion are audited.
"""
from decimal import Decimal, ROUND_CEILING
import os

CREDITS_PER_USD = Decimal("100")
RETAIL_MULTIPLIER = Decimal("2.00")  # legacy minimum, never overrides margin floor
TARGET_MARGIN = Decimal("0.60")
MIN_MARGIN = Decimal("0.45")
COST_STRESS = Decimal("0.15")
PAYMENT_RESERVE = Decimal("0.05")
SETTLEMENT_RUB_PER_USD = Decimal("100")
CREDIT_QUANTUM = Decimal("5")
CREDIT_PACKAGES = (("small", 1000, 990), ("mid", 3000, 2790), ("big", 7000, 6290))


def credit_packages_rub():
    """{credits: rub} from CREDIT_PACKAGES — the single source of pack prices."""
    return {credits: rub for _key, credits, rub in CREDIT_PACKAGES}


def settlement_inputs():
    # Resolve the same effective catalog as checkout, including runtime overrides.
    from neyrobot_prod.credit_store_v201 import catalog
    packs = catalog()
    if not packs or any(p.credits <= 0 or p.rub <= 0 for p in packs):
        raise ValueError("Invalid credit catalog")
    rate = Decimal(os.environ.get("NEYRONIX_PRICING_RUB_PER_USD", str(SETTLEMENT_RUB_PER_USD)))
    crypto_rate = Decimal(os.environ.get("CREDIT_CRYPTO_RUB_PER_USD", "100"))
    if any(not x.is_finite() or x <= 0 for x in (rate, crypto_rate)):
        raise ValueError("Invalid settlement rate")
    return min(Decimal(p.rub) / Decimal(p.credits) for p in packs), max(rate, crypto_rate)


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
    credit_rub, settlement_rate = settlement_inputs()
    net_credit_rub = credit_rub * (1 - PAYMENT_RESERVE)
    baseline = cost * settlement_rate / (net_credit_rub * (1 - TARGET_MARGIN))
    stressed = cost * (1 + COST_STRESS) * settlement_rate / (net_credit_rub * (1 - MIN_MARGIN))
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
