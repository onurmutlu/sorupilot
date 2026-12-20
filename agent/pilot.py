"""Public, ephemeral, synthetic-only SoruPilot read-only demonstration.

No credentials, customer records, file imports, provider calls or prospect delivery.
"""
import json
import os
from datetime import datetime,timezone
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from .__main__ import connect, score
from .discovery import import_rows
from .pipeline import daily, handoff
from .crm import review, transition


def demo():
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
        review(db,1,"approve")
        transition(db,2,"do_not_contact")
        data=handoff(db)
        return {"synthetic_only":True,"external_calls":0,"pipeline":result,
                "staged":data["leads"],"suppression_count":len(data["suppression"])}
    finally:
        db.close()


def page(data):
    rows="".join("<tr>"+"".join(f"<td>{escape(str(value))}</td>" for value in
        (r["name"],r["score"],f'{r["unanswered_count"]}/{r["total_questions"]}',r["status"]))+"</tr>"
        for r in data["staged"])
    return f"""<!doctype html><html lang="tr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>SoruPilot | Pilot</title>
<style>
*{{box-sizing:border-box}}body{{background:#10151e;color:#e5ecf6;font:15px system-ui;margin:0}}
main{{max-width:980px;padding:32px 20px;margin:auto}}h1{{font-size:32px;margin:14px 0}}
.notice{{background:#332b1a;border:1px solid #8e7436;color:#ffdf91;padding:14px;border-radius:8px}}
.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px;margin:24px 0}}
article{{border:1px solid #303d4e;background:#18212e;padding:16px;border-radius:10px}}
strong{{display:block;font-size:28px;color:#83d7bd}}small{{color:#a5b0c1}}table{{width:100%;border-collapse:collapse}}
th,td{{padding:12px;text-align:left;border-bottom:1px solid #303d4e}}th{{color:#a5b0c1}}
.scroll{{overflow:auto}}a{{color:#83d7bd}}p{{line-height:1.55}}
</style></head><body><main><p class="notice">TEST ORTAMI · Yalnızca kurgusal veriler. Gerçek mağaza, mesaj veya ödeme içermez.</p>
<h1>SoruPilot Lead Agent</h1><p>Mağaza analizi → fırsat skoru → operatör onayı → staging aktarımı</p>
<div class="grid"><article><small>Oluşturulan örnek taslak</small><strong>{len(data["pipeline"]["prepared"])}</strong></article>
<article><small>Aktarılabilir kayıt</small><strong>{len(data["staged"])}</strong></article>
<article><small>İletişimi engellenen</small><strong>{data["suppression_count"]}</strong></article>
<article><small>Dış API çağrısı</small><strong>0</strong></article></div>
<h2>Örnek satış kuyruğu</h2><div class="scroll"><table><thead><tr><th>Mağaza</th><th>Skor</th><th>Yanıtsız / toplam</th><th>Durum</th></tr></thead><tbody>{rows}</tbody></table></div>
<p>Veriler her istekte bellek içinde oluşturulur. Bu demo CRM'e yazmaz ve hiçbir mesaj göndermez.</p>
<a href="/v1/demo">Sentetik JSON çıktısı</a></main></body></html>"""


def server(port):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            path=urlsplit(self.path).path
            if path=="/health":
                status,kind,body=200,"application/json",json.dumps({"status":"ok","synthetic_only":True})
            elif path=="/v1/demo":
                status,kind,body=200,"application/json",json.dumps(demo(),ensure_ascii=False)
            elif path=="/":
                status,kind,body=200,"text/html; charset=utf-8",page(demo())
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
