"""Estimates only; never a provider invoice."""
import json
from decimal import Decimal, InvalidOperation


def estimate(rows, pricing_json):
    try:
        pricing = json.loads(pricing_json)
        if not isinstance(pricing, dict):
            return None
        total = Decimal(0)
        for row in rows:
            if row["calls"] != row["measured_calls"]:
                return None
            rates = pricing.get(row["provider"] + "/" + row["model"])
            if not isinstance(rates, dict):
                return None
            a, b = Decimal(str(rates["input"])), Decimal(str(rates["output"]))
            if not a.is_finite() or not b.is_finite() or min(a,b) < 0:
                return None
            total += (a * row["input_tokens"] + b * row["output_tokens"]) / 1000000
        return str(total.quantize(Decimal("0.000001")))
    except (ValueError, TypeError, KeyError, InvalidOperation):
        return None
