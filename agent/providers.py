"""Constrained, single-call AI style selection for evidence-grounded drafts."""
import json
import os

from .crm import CTA, draft


async def ai_draft(db, store_id, llm):
    row = db.execute("""SELECT status,total_questions,unanswered_count,last_scanned_at
                      FROM stores WHERE id=?""", (store_id,)).fetchone()
    if not row or row[0] != "new" or row[1] < 5 or not row[3]:
        raise ValueError("Store is not eligible")
    # Only numeric aggregate evidence leaves the device; no names or question text.
    raw = await llm(
        'Choose the appropriate Turkish B2B call-to-action style. Return only JSON '
        '{"style":"demo"} with style one of demo, trial, discussion. Do not produce copy.',
        [{"role":"user","content":json.dumps({"total_questions":row[1],"unanswered_count":row[2]})}],
    )
    try:
        result = json.loads(raw)
        style = result["style"]
        if not isinstance(style, str) or style not in CTA:
            raise ValueError
    except (ValueError, KeyError, TypeError):
        raise ValueError("Invalid AI style response; no draft stored") from None
    return draft(db,store_id,style,expected_observed=row[3])


async def run_ai(db, store_id, allow_paid=False):
    if not allow_paid:
        raise ValueError("Paid AI call disabled; explicit --allow-paid required")
    from app.llm import make_llm
    provider = os.environ.get("LEAD_LLM_PROVIDER","anthropic")
    key = os.environ.get("LEAD_LLM_API_KEY","")
    model = os.environ.get("LEAD_LLM_MODEL","")
    if provider not in ("anthropic","openai") or not key or not model:
        raise ValueError("Configure LEAD_LLM_PROVIDER, LEAD_LLM_API_KEY and LEAD_LLM_MODEL")
    llm = make_llm(provider,key,model)
    try:
        return await ai_draft(db,store_id,llm)
    finally:
        await llm.close()
