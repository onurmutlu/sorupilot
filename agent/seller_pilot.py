"""Create a private seller audit HTML report in one explicitly scoped operation."""
import os
from pathlib import Path
from .seller_audit import run,AuditError
from .seller_report import report,sample


async def create_report(path, *, demo=False, days=7, authorized=False, live=False, audit=run):
    if demo and (authorized or live):
        raise AuditError("Do not combine synthetic demo with live flags")
    if not demo and not (authorized and live):
        raise AuditError("Live report requires explicit seller authorization and live access")
    if type(days) is not int or not 1<=days<=14:
        raise AuditError("Allowed date window: 1–14 days")
    target=Path(path)
    if target.suffix.lower()!=".html":
        raise AuditError("Output must be an HTML file")
    # Reserve an exclusive private file before any live request; never overwrite.
    fd=os.open(target,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    try:
        data=sample(days) if demo else await audit(days,authorized,live)
        html=report(data)
        with os.fdopen(fd,"w",encoding="utf-8") as handle:
            fd=None
            handle.write(html)
    except BaseException:
        if fd is not None:
            os.close(fd)
        target.unlink(missing_ok=True)
        raise
    return {"mode":"synthetic" if demo else "seller_authorized",
            "report_created":True,"external_calls":0 if demo else data["requests"],
            "crm_written":False,"message_sent":False}
