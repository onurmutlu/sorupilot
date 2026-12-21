from app.costs import estimate

ROW = {"provider":"openai","model":"test","calls":1,"measured_calls":1,"input_tokens":1000000,"output_tokens":500000}
PRICES = '{"openai/test":{"input":2,"output":4}}'

def test_cost():
    assert estimate([ROW], PRICES) == "4.000000"

def test_missing_price():
    assert estimate([ROW], "{}") is None

def test_missing_usage():
    assert estimate([{**ROW,"measured_calls":0}], PRICES) is None

def test_negative_price():
    assert estimate([ROW], '{"openai/test":{"input":-2,"output":4}}') is None
