"""Generate a self-contained, privacy-minimal seller audit HTML report."""
import json
from datetime import datetime,timedelta,timezone
from html import escape
from pathlib import Path

from .seller_audit import STATUSES


def sample(days=7):
    now=datetime.now(timezone.utc)
    return {"source":"synthetic_demo","observed_at":now.isoformat(),
            "window_start":(now-timedelta(days=days)).isoformat(),"window_end":now.isoformat(),
            "status_counts":{"WAITING_FOR_ANSWER":6,"ANSWERED":14},"filtered_total":20,
            "waiting_ratio":0.3,"excluded_other_statuses":True,"atomic_snapshot":False,
            "requests":0,"crm_written":False}


def timestamp(value):
    parsed=datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError("Timestamp must contain timezone")
    return parsed.astimezone(timezone.utc)


def validate(data):
    if not isinstance(data,dict) or data.get("source") not in ("seller_authorized_trendyol_api","synthetic_demo"):
        raise ValueError("Unsupported audit source")
    if data.get("excluded_other_statuses") is not True or data.get("atomic_snapshot") is not False or data.get("crm_written") is not False:
        raise ValueError("Unsupported audit scope")
    start,end,observed=(timestamp(data[key]) for key in ("window_start","window_end","observed_at"))
    if not start<end<=observed or not timedelta(0)<end-start<=timedelta(days=14):
        raise ValueError("Invalid audit window")
    if observed>datetime.now(timezone.utc):
        raise ValueError("Future observations are not allowed")
    counts=data["status_counts"]
    if not isinstance(counts,dict) or set(counts)!=set(STATUSES):
        raise ValueError("Unsupported status counts")
    waiting,answered=(counts[k] for k in STATUSES)
    if any(type(n) is not int or n<0 for n in (waiting,answered)):
        raise ValueError("Invalid counts")
    total=waiting+answered
    if type(data.get("filtered_total")) is not int or data["filtered_total"]!=total:
        raise ValueError("Inconsistent filtered total")
    expected=round(waiting/total,6) if total else None
    ratio=data.get("waiting_ratio")
    if (ratio is not None and type(ratio) not in (float,int)) or ratio!=expected:
        raise ValueError("Inconsistent waiting ratio")
    return waiting,answered,start,end,observed


def report(data):
    waiting,answered,start,end,observed=validate(data)
    total=waiting+answered
    percent=f"%{waiting/total*100:.1f}" if total else "—"
    label="KURGUSAL ÖRNEK · Gerçek mağaza verisi değildir." if data["source"]=="synthetic_demo" else "Satıcı izinli API raporu · Kaynak beyanı bağımsız doğrulanmadı."
    if waiting:
        recommendation="Yanıt bekleyen soruları önceliklendirin. SoruPilot ile ürün bilgisine dayalı cevap taslaklarını satıcı onayına sunan kısa bir pilot değerlendirin."
    elif total:
        recommendation="Bu gözlemde bekleyen soru yok. Yoğun saatlerde yanıt süresini ölçmek ve iş yükünü karşılaştırmak için pilot değerlendirin."
    else:
        recommendation="Yeterli gözlem yok. Yeni bir izinli veri penceresiyle değerlendirmeyi tekrarlayın."
    def fmt(dt):
        return dt.strftime("%d.%m.%Y %H:%M UTC")
    width=round(waiting/total*100,2) if total else 0
    return f"""<!doctype html><html lang="tr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>SoruPilot | Soru performansı raporu</title>
<style>
*{{box-sizing:border-box}}body{{margin:0;background:#f4f6f9;color:#142033;font:16px system-ui}}
main{{max-width:920px;margin:auto;padding:40px 24px}}header{{border-bottom:1px solid #ccd7e4;padding-bottom:16px}}
h1{{font-size:32px;line-height:1.2;margin:12px 0}}h2{{font-size:20px;margin-top:30px}}p{{line-height:1.6}}
small,.muted{{color:#54657c}}.notice{{border-left:4px solid #987928;padding:12px;background:#fff4d9}}
.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(145px,1fr));gap:12px;margin:24px 0}}
article{{padding:16px;border:1px solid #cfd9e5;border-radius:10px;background:white}}
strong{{display:block;font-size:28px;margin-top:6px}}.bar{{height:22px;background:#cad5e4;border-radius:6px;overflow:hidden}}
.fill{{height:100%;background:#255f53;width:{width}%}}.legend{{display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap}}
@media print{{body{{background:white}}main{{padding:0}}article{{break-inside:avoid}}}}
@media(max-width:500px){{main{{padding:20px 12px}}h1{{font-size:26px}}}}
</style></head><body><main><header><small>SİYAHKARE / SORUPILOT</small><h1>Soru performansı raporu</h1>
<p class="notice">{escape(label)}</p><p class="muted">Kapsam: {fmt(start)} – {fmt(end)}<br>Gözlem: {fmt(observed)}</p></header>
<div class="grid"><article>Yanıt bekleyen<strong>{waiting}</strong></article><article>Yanıtlanmış<strong>{answered}</strong></article>
<article>İki durum toplamı<strong>{total}</strong></article><article>Bekleme oranı<strong>{percent}</strong></article></div>
<h2>Filtrelenen soru dağılımı</h2>
<div class="bar" role="img" aria-label="Yanıt bekleme oranı {percent}"><div class="fill"></div></div>
<p class="legend"><span>Yanıt bekleyen: {waiting}</span><span>Yanıtlanmış: {answered}</span></p>
<h2>Önerilen pilot adımı</h2><p>{escape(recommendation)}</p>
<h2>Ölçümün sınırları</h2>
<p>Yalnızca WAITING_FOR_ANSWER ve ANSWERED durumları dahil. Diğer durumlar kapsam dışıdır. İki ayrı sorgu tek bir atomik gözlem değildir; sayılar sorgular arasında değişebilir. Bekleme oranı tüm müşteri sorularının oranı değildir. Yanıt hızı, dönüşüm, tasarruf ve gelir bu verilerden hesaplanmamıştır.</p>
<p class="muted">Raporda satıcı kimliği, müşteri mesajları, müşteri bilgileri veya kimlik bilgileri bulunmaz. Veri CRM'e yazılmaz. Dış mesaj iletilmez.</p>
</main></body></html>"""


def from_file(path):
    source=Path(path)
    if source.stat().st_size>100_000:
        raise ValueError("Audit file too large")
    return report(json.loads(source.read_text(encoding="utf-8")))
