"""Operator-configured USD per million tokens; never infer missing prices."""
import json
import os
from decimal import Decimal, InvalidOperation


def estimate(rows, raw_rates=None):
    try:
        rates = json.loads(os.getenv("AI_TOKEN_RATES_JSON", "{}") if raw_rates is None else raw_rates)
        if not isinstance(rates, dict):
            rates = {}
    except (ValueError, TypeError):
        rates = {}
    total = Decimal(0)
    complete = bool(rows)
    for row in rows:
        try:
            rate = rates[row["provider"] + "/" + row["model"]]
            a, b = Decimal(str(rate["input"])), Decimal(str(rate["output"]))
            if not a.is_finite() or not b.is_finite() or min(a,b) < 0:
                raise ValueError()
            if row["measured_calls"] != row["calls"]:
                raise ValueError()
            total += (a * row["input_tokens"] + b * row["output_tokens"]) / 1000000
        except (KeyError, TypeError, ValueError, InvalidOperation):
            complete = False
    return {"cost_usd": float(round(total, 8)) if complete else None,
            "cost_complete": complete, "cost_method": "configured_standard_token_rates_estimate"}
