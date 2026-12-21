"""Public synthetic pilot. No real credentials, polling, or external API calls."""
import sqlite3
import tempfile
from pathlib import Path
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
WEB = Path(__file__).resolve().parents[1] / "webapp"

@app.get("/health")
def health():
    return {"ok": True, "mode": "synthetic"}

@app.get("/health/db")
def db_health():
    from app.store import Store
    with tempfile.TemporaryDirectory() as folder:
        path = str(Path(folder) / "probe.sqlite3")
        store = Store(path)
        store.ensure_store(123456, "Synthetic")
        with sqlite3.connect(path) as db:
            ok = db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            count = db.execute("SELECT COUNT(*) FROM stores").fetchone()[0]
        if not ok or count != 1:
            raise HTTPException(503, "Database probe failed")
    return {"ok": True, "write_read": True, "integrity": True, "persistent_storage_verified": False}

@app.get("/")
def landing():
    return FileResponse(WEB / "site.html")

@app.get("/api/me")
@app.get("/api/admin/metrics")
def unauthorized():
    raise HTTPException(401, "Synthetic pilot: authentication disabled")
