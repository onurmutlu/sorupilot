"""Authenticated loopback-only operator console; no external API or outreach."""
import base64
import hashlib
import hmac
import os
import secrets
from html import escape
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs

from . import crm
from .pipeline import daily, handoff
import json

LABELS = {"new":"Yeni","drafted":"Onay bekliyor","approved":"Onaylandı",
          "contacted":"İletişim kuruldu","replied":"Yanıt geldi","trial":"Deneme",
          "customer":"Müşteri","rejected":"Reddedildi","do_not_contact":"İletişim kapalı"}
CSS = """
*{box-sizing:border-box}body{margin:0;color:#e4e9f1;background:#10151e;font:15px system-ui,sans-serif}
main{max-width:1180px;margin:auto;padding:36px 24px}header{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}
h1{font-size:28px;margin:0}h2{font-size:18px;margin:0 0 14px}small,.muted{color:#a5b0c1}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(135px,1fr));gap:12px;margin:24px 0}
.metric,article{background:#18212e;border:1px solid #303d4e;border-radius:12px;padding:18px}
.metric strong{display:block;font-size:28px;margin-top:8px;color:#83d7bd}article{margin:12px 0}
form{display:inline-block;margin:4px}button,a.button{background:#224a45;color:#d9fff4;border:1px solid #39776c;
padding:9px 12px;border-radius:8px;font:inherit;cursor:pointer;text-decoration:none}
button:focus-visible,a:focus-visible{outline:2px solid #c0e8ff}button.danger{background:#38252d;border-color:#794959;color:#ffd8df}
.line{display:flex;justify-content:space-between;gap:12px;align-items:center;flex-wrap:wrap}
.score{color:#83d7bd;font-weight:700}blockquote{background:#10151e;border-left:3px solid #83d7bd;margin:12px 0;padding:12px;white-space:pre-wrap;overflow-wrap:anywhere}
a{color:#83d7bd}.empty{padding:40px;text-align:center;color:#a5b0c1}
@media(max-width:600px){main{padding:20px 12px}.metric,article{padding:12px}}
"""


def esc(value):
    return escape(str(value), quote=True)


def button(token, action, label, ident=None, revision=None, danger=False):
    return ('<form action="/action" method="post">'
            f'<input type="hidden" name="csrf" value="{esc(token)}">'
            f'<input type="hidden" name="action" value="{esc(action)}">'
            + (f'<input type="hidden" name="id" value="{int(ident)}">' if ident is not None else "")
            + (f'<input type="hidden" name="revision" value="{int(revision)}">' if revision is not None else "")
            + f'<button class="{"danger" if danger else ""}" type="submit">{esc(label)}</button></form>')


def render(db, token):
    stats=dict(db.execute("SELECT status,COUNT(*) FROM stores GROUP BY status"))
    metrics="".join(f'<div class="metric"><small>{LABELS[k]}</small><strong>{stats.get(k,0)}</strong></div>'
                    for k in ("new","drafted","approved","trial","customer"))
    cards=[]
    rows=db.execute("""SELECT s.id,s.name,s.category,s.score,s.status,s.total_questions,
      s.unanswered_count,s.last_scanned_at,d.message_text,
      (SELECT MAX(id) FROM events WHERE store_id=s.id AND type='draft_created')
      FROM stores s LEFT JOIN drafts d ON d.store_id=s.id ORDER BY s.score DESC,s.id""")
    for ident,name,category,score,status,total,waiting,observed,message,revision in rows:
        actions=""
        if status=="new":
            actions=button(token,"draft","Taslak hazırla",ident)
        elif status=="drafted" and revision is not None:
            actions=button(token,"approve","Onayla",ident,revision)+button(token,"reject","Reddet",ident,revision,True)
        else:
            for target in sorted(crm.NEXT.get(status,[])):
                actions+=button(token,target,LABELS[target]+" olarak kaydet",ident)
        if status!="do_not_contact":
            actions+=button(token,"do_not_contact","İletişimi kapat",ident,danger=True)
        cards.append(f'<article><div class="line"><h2>{esc(name)}</h2><span class="score">{score:.1f}/100 · {esc(LABELS.get(status,status))}</span></div>'
                     f'<p class="muted">{esc(category or "Kategori yok")} · {waiting}/{total} yanıtsız · {esc(observed or "Gözlem yok")}</p>'
                     +(f'<blockquote>{esc(message)}</blockquote>' if message and status not in crm.TERMINAL else "")+
                     actions+"</article>")
    return ('<!doctype html><html lang="tr"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>SoruPilot · Satış operasyonu</title><style>'+CSS+'</style><main><header>'
            '<div><h1>SoruPilot · Satış operasyonu</h1><small>Yerel operatör konsolu · otomatik gönderim yok</small></div><div>'
            +button(token,"daily","Günlük taslak kuyruğu")+'<a class="button" href="/handoff">JSON aktar</a></div></header>'
            '<div class="grid">'+metrics+'</div><h2>Mağazalar</h2>'+("".join(cards) or '<p class="empty">Henüz mağaza yok. CLI ile izinli veri içe aktarın.</p>')+'</main></html>')


def make_server(db_path, password, port=8765):
    if len(password)<16:
        raise ValueError("Dashboard password must be at least 16 characters")
    from .__main__ import connect
    token=secrets.token_urlsafe(32)
    expected=hashlib.sha256(("operator:"+password).encode()).digest()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):
            pass

        def reply(self,status,body="",content_type="text/plain; charset=utf-8",headers=None):
            data=body.encode()
            self.send_response(status)
            self.send_header("Content-Type",content_type)
            self.send_header("Content-Length",str(len(data)))
            self.send_header("Cache-Control","no-store")
            self.send_header("X-Content-Type-Options","nosniff")
            self.send_header("X-Frame-Options","DENY")
            self.send_header("Content-Security-Policy","default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
            for k,v in (headers or {}).items():
                self.send_header(k,v)
            self.end_headers()
            self.wfile.write(data)

        def authorized(self):
            if self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}":
                self.reply(403,"Invalid host")
                return False
            try:
                auth=self.headers.get("Authorization","")
                if not auth.startswith("Basic "):
                    raise ValueError
                candidate=hashlib.sha256(base64.b64decode(auth[6:],validate=True)).digest()
                if not hmac.compare_digest(candidate,expected):
                    raise ValueError
            except (ValueError,TypeError):
                self.reply(401,"Authentication required",headers={"WWW-Authenticate":'Basic realm="SoruPilot local"'})
                return False
            return True

        def do_GET(self):
            if not self.authorized():
                return
            db=connect(db_path)
            try:
                if self.path=="/":
                    self.reply(200,render(db,token),"text/html; charset=utf-8")
                elif self.path=="/handoff":
                    self.reply(200,json.dumps(handoff(db),ensure_ascii=False),"application/json; charset=utf-8",
                               {"Content-Disposition":'attachment; filename="sorupilot-handoff.json"'})
                else:
                    self.reply(404,"Not found")
            finally:
                db.close()

        def do_POST(self):
            if not self.authorized():
                return
            if self.path!="/action":
                self.reply(404,"Not found")
                return
            try:
                size=int(self.headers.get("Content-Length","0"))
                if not 0<size<=4096 or self.headers.get_content_type()!="application/x-www-form-urlencoded":
                    raise ValueError
                if self.headers.get("Origin") not in (None,f"http://127.0.0.1:{self.server.server_port}"):
                    raise ValueError
                fields=parse_qs(self.rfile.read(size).decode(),max_num_fields=8,strict_parsing=True)
                if any(len(v)!=1 for v in fields.values()) or not hmac.compare_digest(fields.get("csrf",[""])[0],token):
                    raise ValueError
                action=fields["action"][0]
                db=connect(db_path)
                try:
                    if action=="daily":
                        daily(db)
                    else:
                        ident=int(fields["id"][0])
                        if action=="draft":
                            crm.draft(db,ident)
                        elif action in ("approve","reject"):
                            crm.review(db,ident,action,int(fields["revision"][0]))
                        else:
                            crm.transition(db,ident,action)
                finally:
                    db.close()
            except (KeyError,ValueError,UnicodeError):
                self.reply(400,"Invalid, stale or unauthorized action")
                return
            self.reply(303,headers={"Location":"/"})

    return HTTPServer(("127.0.0.1",port),Handler)


def serve(db_path, port=8765):
    password=os.getenv("LEAD_DASHBOARD_PASSWORD")
    if not password:
        password=secrets.token_urlsafe(24)
        print("Temporary password:",password,flush=True)
    server=make_server(db_path,password,port)
    print(f"Local console: http://127.0.0.1:{server.server_port} (user: operator)",flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
