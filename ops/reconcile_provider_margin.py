"""Read-only reconciliation of normalized provider charges and settled orders.
Input CSVs must contain stable operation IDs; never infer matches by timestamp.
"""
import argparse
import csv
import json
from decimal import Decimal
from neyronix_margin_monitor import classify_margin

def reconcile(charges, orders):
    costs, seen, revenue = {}, set(), {}
    for row in charges:
        event, operation = row["event_id"].strip(), row["operation_id"].strip()
        amount = Decimal(row["cost_rub"])
        if not event or not operation or event in seen or not amount.is_finite():
            raise ValueError("Invalid or duplicate provider event")
        seen.add(event)
        costs[operation] = costs.get(operation, Decimal(0)) + amount
    for row in orders:
        operation = row["operation_id"].strip()
        amount = Decimal(row["net_revenue_rub"])
        if not operation or operation in revenue or not amount.is_finite() or amount < 0:
            raise ValueError("Invalid or duplicate settled order")
        revenue[operation] = amount
    if any(v < 0 for v in costs.values()):
        raise ValueError("Net provider refund exceeds recorded charges")
    matched = costs.keys() & revenue.keys()
    states = {}
    for key in matched:
        state = classify_margin(revenue[key], costs[key])["state"]
        states[state] = states.get(state, 0) + 1
    return {"matched": len(matched), "unmatched_provider_operations": len(costs.keys()-revenue.keys()),
            "unmatched_orders": len(revenue.keys()-costs.keys()),
            "unmatched_cost_rub": str(sum((costs[k] for k in costs.keys()-revenue.keys()), Decimal(0))),
            "states": states}

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("charges")
    parser.add_argument("orders")
    args = parser.parse_args()
    with open(args.charges, encoding="utf-8-sig", newline="") as a, open(args.orders, encoding="utf-8-sig", newline="") as b:
        result = reconcile(csv.DictReader(a), csv.DictReader(b))
    print(json.dumps(result, ensure_ascii=False))
    return 2 if result["unmatched_provider_operations"] or result["unmatched_orders"] or result["states"].get("critical") or result["states"].get("unfunded_cost") else 0

if __name__ == "__main__":
    raise SystemExit(main())
