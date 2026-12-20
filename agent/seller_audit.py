"""Read-only, explicitly authorized Trendyol aggregate audit (no CRM writes)."""
import os
import re
from datetime import datetime, timedelta, timezone

STATUSES = ("WAITING_FOR_ANSWER","ANSWERED")


class AuditError(ValueError):
    pass


def check_count(data, status):
    if not isinstance(data,dict):
        raise AuditError("Invalid API response")
    total=data.get("totalElements")
    content=data.get("content")
    if type(total) is not int or total<0 or not isinstance(content,list) or len(content)>1:
        raise AuditError("Missing or invalid pagination metadata")
    if len(content)!=(1 if total else 0):
        raise AuditError("Inconsistent pagination metadata")
    if content and (not isinstance(content[0],dict) or content[0].get("status")!=status):
        raise AuditError("API response status did not match the requested filter")
    return total


async def collect(seller_id, days, fetch, now=None):
    """fetch(path, params) is injectable; only two GET requests, aggregate only."""
    if not re.fullmatch(r"[0-9]{1,20}",str(seller_id)) or int(seller_id)<=0:
        raise AuditError("Invalid seller ID")
    if type(days) is not int or not 1<=days<=14:
        raise AuditError("Allowed date window: 1–14 days")
    now=now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise AuditError("Timestamp must contain timezone")
    now=now.astimezone(timezone.utc)
    start=now-timedelta(days=days)
    endpoint=f"/integration/qna/sellers/{seller_id}/questions/filter"
    counts={}
    for status in STATUSES:
        params={"startDate":int(start.timestamp()*1000),"endDate":int(now.timestamp()*1000),
                "status":status,"page":0,"size":1,"orderByField":"CreatedDate","orderByDirection":"ASC"}
        counts[status]=check_count(await fetch(endpoint,params),status)
    total=sum(counts.values())
    return {"source":"seller_authorized_trendyol_api","seller_id":str(seller_id),
            "observed_at":now.isoformat(),"window_start":start.isoformat(),"window_end":now.isoformat(),
            "status_counts":counts,"filtered_total":total,
            "waiting_ratio":round(counts["WAITING_FOR_ANSWER"]/total,6) if total else None,
            "excluded_other_statuses":True,"atomic_snapshot":False,"requests":2,
            "crm_written":False}


async def run(days, seller_authorized=False, allow_live=False):
    if not seller_authorized or not allow_live:
        raise AuditError("Both --seller-authorized and --allow-live are required")
    seller_id=os.getenv("LEAD_TRENDYOL_SELLER_ID","")
    key=os.getenv("LEAD_TRENDYOL_API_KEY","").strip()
    secret=os.getenv("LEAD_TRENDYOL_API_SECRET","").strip()
    integrator=os.getenv("LEAD_TRENDYOL_INTEGRATOR","SiyahKare")
    if not key or not secret or not re.fullmatch(r"[A-Za-z0-9]{1,30}",integrator):
        raise AuditError("Configure seller ID, API key, secret and integrator privately")
    if not re.fullmatch(r"[0-9]{1,20}",seller_id) or int(seller_id)<=0:
        raise AuditError("Invalid seller ID")
    if type(days) is not int or not 1<=days<=14:
        raise AuditError("Allowed date window: 1–14 days")
    import httpx
    async with httpx.AsyncClient(timeout=15,follow_redirects=False,trust_env=False,
                                auth=httpx.BasicAuth(key,secret),
                                headers={"User-Agent":f"{seller_id} - {integrator}","Accept":"application/json"}) as client:
        async def fetch(path,params):
            try:
                response=await client.get("https://apigw.trendyol.com"+path,params=params)
            except httpx.HTTPError:
                raise AuditError("Trendyol connection failed") from None
            if response.status_code!=200:
                raise AuditError(f"Trendyol audit stopped (HTTP {response.status_code})")
            try:
                return response.json()
            except ValueError:
                raise AuditError("Invalid JSON response") from None
        return await collect(seller_id,days,fetch)
