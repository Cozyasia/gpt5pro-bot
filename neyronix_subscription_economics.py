"""Read-only subscription economics; never changes grants or existing balances."""
from decimal import Decimal
from neyronix_pricing import PAYMENT_RESERVE, TARGET_MARGIN, MIN_MARGIN, COST_STRESS, settlement_inputs

def audit_subscription(price_rub, credits, other_cost_rub=0):
    price, count, other = map(lambda x: Decimal(str(x)), (price_rub, credits, other_cost_rub))
    if any(not x.is_finite() for x in (price, count, other)) or price <= 0 or count < 0 or other < 0:
        raise ValueError("Invalid subscription economics")
    credit_rub, _ = settlement_inputs()
    net = price * (1 - PAYMENT_RESERVE)
    generation_budget = count * credit_rub * (1 - PAYMENT_RESERVE) * (1 - TARGET_MARGIN)
    stressed = generation_budget * (1 + COST_STRESS)
    return {
        "net_revenue_rub": net,
        "generation_budget_rub": generation_budget,
        "other_cost_headroom_target_rub": net * (1 - TARGET_MARGIN) - generation_budget,
        "other_cost_headroom_stress_rub": net * (1 - MIN_MARGIN) - stressed,
        "estimated_margin": 1 - (generation_budget + other) / net,
        "stressed_margin": 1 - (stressed + other * (1 + COST_STRESS)) / net,
        "passes": generation_budget + other <= net * (1 - TARGET_MARGIN) and stressed + other * (1 + COST_STRESS) <= net * (1 - MIN_MARGIN),
    }
