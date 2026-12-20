"""Aggregate a seller-authorized status export without persisting customer records."""
import json
from .discovery import import_rows


def import_audit(db, path, score, authorized=False):
    if not authorized:
        raise ValueError("Seller authorization must be explicitly confirmed")
    with open(path, encoding="utf-8") as handle:
        payload=json.load(handle)
    if not isinstance(payload,dict) or payload.get("complete_for_scope") is not True:
        raise ValueError("Export must cover the declared scope completely")
    questions=payload.get("questions")
    if not isinstance(questions,list) or len(questions)>100000:
        raise ValueError("Expected at most 100000 question status records")
    allowed={"WAITING_FOR_ANSWER","ANSWERED","REJECTED","REPORTED"}
    seen=set()
    total=unanswered=0
    for item in questions:
        if not isinstance(item,dict):
            raise ValueError("Invalid status record")
        ident=item.get("id")
        status=item.get("status")
        if type(ident) not in (int,str) or not str(ident) or str(ident) in seen or status not in allowed:
            raise ValueError("Missing/duplicate ID or unknown question status")
        seen.add(str(ident))
        if status in ("ANSWERED","WAITING_FOR_ANSWER"):
            total+=1
            unanswered+=status=="WAITING_FOR_ANSWER"
    row={key:payload[key] for key in ("name","store_url","observed_at")}
    row["category"]=payload.get("category","")
    row.update(total_questions=total,unanswered_count=unanswered)
    return import_rows(db,[row],score,source="seller_authorized_status_export")
