"""Public, ephemeral, synthetic-only SoruPilot read-only demonstration.

No credentials, customer records, file imports, provider calls or prospect delivery.
"""
import json
import os
from datetime import datetime,timezone
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs

from .__main__ import connect, score
from .discovery import import_rows
from .pipeline import daily, handoff
from .crm import review, transition


SCENARIOS = {
    "example": "Örnek sonuç",
    "queue": "Taslak kuyruğu",
    "approve": "Onay simülasyonu",
    "reject": "Ret simülasyonu",
    "optout": "İletişimi kapat",
}
LABELS = {
    "new": "Yeni", "drafted": "Onay bekliyor", "approved": "Onaylandı",
    "rejected": "Reddedildi", "do_not_contact": "İletişim kapalı",
}
def demo(scenario="example"):
    if scenario not in SCENARIOS:
        raise ValueError("Unknown scenario")
    now=datetime.now(timezone.utc)
    db=connect(":memory:")
    try:
        rows=[]
        for i,(name,total,waiting) in enumerate([
            ("Kurgusal Ev & Yaşam",20,15),("Kurgusal Teknoloji",10,6),
            ("Kurgusal Moda",15,9),("Kurgusal Kitap",10,1)],1):
            rows.append(dict(name=name,store_url=f"https://www.trendyol.com/magaza/synthetic-demo-{i}",
                             category="Sentetik",observed_at=now.isoformat(),total_questions=total,
                             unanswered_count=waiting))
        import_rows(db,rows,score,source="synthetic_demo")
        result=daily(db,now=now)
        if scenario in ("example","approve"):
            review(db,1,"approve")
        if scenario in ("example","optout"):
            transition(db,2,"do_not_contact")
        if scenario=="reject":
            review(db,1,"reject")
        data=handoff(db)
        drafts = [
            {"name":name,"status":status,"message":message}
            for name,status,message in db.execute("""SELECT s.name,s.status,d.message_text
                FROM stores s JOIN drafts d ON d.store_id=s.id
                WHERE s.status IN ('drafted','approved') ORDER BY s.score DESC""")
        ]
        counts=dict(db.execute("SELECT status,COUNT(*) FROM stores GROUP BY status"))
        return {"synthetic_only":True,"external_calls":0,"scenario":scenario,
                "drafts":drafts,"status_counts":counts,"pipeline":result,
                "staged":data["leads"],"suppression_count":len(data["suppression"])}
    finally:
        db.close()


def page(data):
    scenario=data["scenario"]
    rows="".join(
        f'<article class="lead"><div class="line"><h3>{escape(r["name"])}</h3>'
        f'<span class="pill">{escape(LABELS.get(r["status"],r["status"]))}</span></div>'
        f'<div class="line"><span class="muted">{r["unanswered_count"]}/{r["total_questions"]} yanıtsız</span><b>{r["score"]:.1f}/100</b></div>'
        f'<meter min="0" max="100" value="{r["score"]}">{r["score"]}</meter></article>'
        for r in sorted(data["staged"],key=lambda item: -item["score"]))
    tabs="".join(f'<a class="tab {"active" if key==scenario else ""}" href="/?scenario={key}"'
                 + (' aria-current="page"' if key==scenario else '')+f'>{escape(label)}</a>'
                 for key,label in SCENARIOS.items())
    drafts="".join(
        f'<article><div class="line"><h3>{escape(d["name"])}</h3>'
        f'<span class="pill">{escape(LABELS[d["status"]])}</span></div>'
        f'<blockquote>{escape(d["message"])}</blockquote></article>'
        for d in data["drafts"])
    cnt=data["status_counts"]
    return f"""<!doctype html><html lang="tr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>SoruPilot | Lead Agent Demo</title>
<style>
*{{box-sizing:border-box}}body{{background:#10151e;color:#e5ecf6;font:15px system-ui;margin:0}}
main{{max-width:1120px;padding:32px 20px;margin:auto}}h1{{font-size:32px;margin:14px 0}}h2{{font-size:20px;margin:24px 0 12px}}h3{{font-size:15px;margin:0}}
.notice{{background:#332b1a;border:1px solid #8e7436;color:#ffdf91;padding:14px;border-radius:8px}}
.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:12px;margin:24px 0}}
article{{border:1px solid #303d4e;background:#18212e;padding:16px;border-radius:10px}}
strong{{display:block;font-size:28px;color:#83d7bd}}small,.muted{{color:#a5b0c1}}
.columns{{display:grid;grid-template-columns:1fr 1fr;gap:20px}}.stack{{display:grid;gap:10px}}
.line{{display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap}}
.lead .line{{margin-bottom:12px}}.pill{{border-radius:16px;padding:5px 9px;background:#263849;color:#d6e6f6;font-size:12px}}
meter{{display:block;width:100%;height:12px;accent-color:#83d7bd}}
.tabs{{display:flex;gap:8px;flex-wrap:wrap}}.tab{{background:#263849;border:1px solid #384a60;color:#e5ecf6;border-radius:8px;padding:10px 13px;text-decoration:none}}
.active{{background:#28594d;border-color:#83d7bd}}a:focus-visible{{outline:2px solid #c0e8ff}}
blockquote{{border-left:3px solid #83d7bd;margin:14px 0 0;padding:0 0 0 12px;color:#d4dfed;line-height:1.6}}
a{{color:#83d7bd}}p{{line-height:1.55}}footer{{margin-top:24px}}
@media(max-width:680px){{main{{padding:20px 12px}}.columns{{grid-template-columns:1fr}}h1{{font-size:27px}}.grid{{gap:8px}}}}
</style></head><body><main><p class="notice">TEST ORTAMI · Yalnızca kurgusal veriler. Gerçek mağaza, mesaj veya ödeme içermez.</p>
<h1>SoruPilot Lead Agent</h1><p>Mağaza analizi → fırsat skoru → operatör onayı → staging aktarımı</p>
<nav class="tabs" aria-label="Demo senaryosu">{tabs}</nav>
<p class="muted">Bir senaryo seçin. Her seçim gerçek yerel CRM kurallarıyla, yeni bir bellek içi veritabanında çalışır; kayıtlar kalıcı değildir.</p>
<div class="grid"><article><small>Onay bekleyen</small><strong>{cnt.get("drafted",0)}</strong></article>
<article><small>Onaylanan</small><strong>{cnt.get("approved",0)}</strong></article>
<article><small>Aktarılabilir kayıt</small><strong>{len(data["staged"])}</strong></article>
<article><small>Engellenen</small><strong>{data["suppression_count"]}</strong></article></div>
<div class="columns"><section><h2>Mağaza fırsatları</h2><p class="muted">Skor: yanıtsız soru oranı ve mevcut gecikme verileri. Satış olasılığı değildir.</p><div class="stack">{rows}</div></section>
<section><h2>Mesaj taslakları</h2><p class="muted">Yerel şablondan oluşturulur. Onay hiçbir mesaj göndermez.</p><div class="stack">{drafts or "<p>Bekleyen veya onaylı taslak bulunmuyor.</p>"}</div></section></div>
<footer><a href="/report">Örnek müşteri raporu</a> · <a href="/v1/demo?scenario={scenario}">Bu senaryonun JSON çıktısı</a><p class="muted">Dış API çağrısı: 0 · CRM verisi yazılmadı.</p></footer></main></body></html>"""


def server(port):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            parsed=urlsplit(self.path)
            path=parsed.path
            scenario=parse_qs(parsed.query).get("scenario",["example"])[0] if len(parsed.query)<=2048 else "invalid"
            if scenario not in SCENARIOS and path in ("/","/v1/demo"):
                self.send_error(400,"Unknown synthetic scenario")
                return
            if path=="/health":
                status,kind,body=200,"application/json",json.dumps({"status":"ok","synthetic_only":True})
            elif path=="/v1/demo":
                status,kind,body=200,"application/json",json.dumps(demo(scenario),ensure_ascii=False)
            elif path=="/report":
                from .seller_report import report,sample
                status,kind,body=200,"text/html; charset=utf-8",report(sample())
            elif path=="/":
                status,kind,body=200,"text/html; charset=utf-8",page(demo(scenario))
            else:
                status,kind,body=404,"text/plain","Not found"
            raw=body.encode()
            self.send_response(status)
            self.send_header("Content-Type",kind)
            self.send_header("Content-Length",str(len(raw)))
            self.send_header("Cache-Control","no-store")
            self.send_header("X-Content-Type-Options","nosniff")
            self.send_header("X-Robots-Tag","noindex, nofollow")
            self.send_header("Content-Security-Policy","default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
            self.end_headers()
            self.wfile.write(raw)
        def do_POST(self):
            self.send_error(405,"Read-only synthetic demo")
    return ThreadingHTTPServer(("0.0.0.0",port),Handler)


if __name__=="__main__":
    if os.getenv("SORUPILOT_PILOT_MODE")!="synthetic-only":
        raise SystemExit("Explicit synthetic-only mode required")
    http=server(int(os.environ.get("PORT","10000")))
    try:
        http.serve_forever()
    finally:
        http.server_close()
