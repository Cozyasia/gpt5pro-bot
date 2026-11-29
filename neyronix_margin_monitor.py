"""Internal margin classification for reconciled provider charges.
Actual revenue and costs must be supplied by settlement reconciliation.
"""
from decimal import Decimal
from neyronix_pricing import TARGET_MARGIN, MIN_MARGIN

WARNING_MARGIN = Decimal("0.55")

def classify_margin(net_revenue_rub, actual_cost_rub):
    revenue, cost = (Decimal(str(v)) for v in (net_revenue_rub, actual_cost_rub))
    if any(not v.is_finite() or v < 0 for v in (revenue, cost)):
        raise ValueError("Invalid reconciliation amounts")
    margin = 1 - cost / revenue if revenue else None
    if not revenue:
        state = "unfunded_cost" if cost else "no_revenue"
    elif margin < MIN_MARGIN:
        state = "critical"
    elif margin < WARNING_MARGIN:
        state = "warning"
    elif margin < TARGET_MARGIN:
        state = "below_target"
    else:
        state = "healthy"
    return {"state": state, "margin": margin, "contribution_rub": revenue - cost}
