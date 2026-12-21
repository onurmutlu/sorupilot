"""Local answer diagnostics; scores are heuristics, not factual verification."""
from .assistant import policy_problems
from .trendyol import MIN_ANSWER, MAX_ANSWER


def assess(answer: str, confident: bool, product_found: bool) -> dict:
    flags = []
    score = 100
    if not MIN_ANSWER <= len(answer.strip()) <= MAX_ANSWER:
        flags.append("length")
        score -= 40
    if len(answer) > 600:
        flags.append("verbose")
        score -= 10
    problems = policy_problems(answer)
    if problems:
        flags.append("policy")
        score -= 50
    if not product_found:
        flags.append("missing_product")
        score -= 25
    if not confident:
        flags.append("manual_review")
        score -= 20
    return {"score": max(0, score), "flags": flags, "policy_problems": problems,
            "review_required": bool(flags), "method": "heuristic_v1"}
