"""Prompt, output parsing and safety checks for Trendyol answers."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass

from .trendyol import MAX_ANSWER, MIN_ANSWER


@dataclass
class Draft:
    answer: str
    confident: bool       # True: safe to publish without the seller (only used in auto mode)
    note: str             # why the seller should look at it


SYSTEM = """Sen "{store}" adlı Trendyol mağazasının müşteri sorularını cevaplayan asistansın.
Müşteri bir ürün hakkında Trendyol'da soru sordu. Cevabın ürün sayfasında herkese açık yayınlanacak.

MAĞAZA KURALLARI (kargo, iade, garanti vb. — satıcı yazdı):
{rules}

ÜSLUP: {tone}
{signature_line}
{examples}
KESİN KURALLAR:
1. Sadece ÜRÜN BİLGİSİ ve MAĞAZA KURALLARI'nda yazanlara dayan. Orada olmayan bir şeyi (ölçü, malzeme, uyumluluk,
   kargo günü, kampanya, stok tarihi) asla tahmin etme, uydurma.
2. Bilgi yetersizse: kısa, kibar ve doğru bir cevap taslağı yaz (ör. "Bu konuda net bilgi için kontrol edip size
   dönüş yapacağız.") ve "confident": false yap; "note" alanına satıcının neyi kontrol etmesi gerektiğini yaz.
3. Şu durumlarda HER ZAMAN "confident": false: şikâyet, iade/değişim talebi, kargo gecikmesi, hasarlı/eksik ürün,
   sağlık/güvenlik/tıbbi konular, yasal konular, garanti istisnası, fiyat pazarlığı, özel sipariş, toptan alım.
4. Trendyol kuralları: telefon numarası, e-posta, web sitesi, sosyal medya hesabı, WhatsApp verme; müşteriyi
   Trendyol dışına yönlendirme; başka satıcı ya da marka kötüleme. Rakip fiyatı konuşma.
5. Türkçe, nazik, net ve kısa yaz (genelde 1-3 cümle). Müşteriye "siz" diye hitap et. Emoji kullanma.
   Cevap en az {min_len}, en fazla 600 karakter olsun.
6. Yapay zekâ olduğunu söyleme, mağaza adına konuş.

SADECE şu JSON ile cevap ver:
{{"answer": "müşteriye yayınlanacak cevap", "confident": true, "note": "satıcı için not ya da boş"}}"""


def system_prompt(store: dict, examples: list[dict] | None = None) -> str:
    signature = (store.get("signature") or "").strip()
    example_text = ""
    if examples:
        lines = [f"- Soru: {e['text'][:200]}\n  Cevap: {e['final_answer'][:300]}" for e in examples]
        example_text = "\nMAĞAZANIN ÖNCEKİ CEVAPLARI (bu üslubu takip et):\n" + "\n".join(lines) + "\n"
    return SYSTEM.format(
        store=store.get("store_name") or "Mağaza",
        rules=(store.get("rules") or "").strip() or "(Satıcı henüz kural yazmadı — kargo/iade gibi konularda "
                                                    "kesin bilgi verme, confident=false yap.)",
        tone=(store.get("tone") or "").strip() or "Samimi ama profesyonel.",
        signature_line=f"Cevabı şu imzayla bitir: {signature}\n" if signature else "",
        examples=example_text,
        min_len=MIN_ANSWER,
    )


def question_message(question: dict, product: dict | None) -> str:
    parts = [f"ÜRÜN: {question.get('product_name') or (product or {}).get('title') or 'bilinmiyor'}"]
    if product:
        if product.get("brand"):
            parts.append(f"Marka: {product['brand']}")
        if product.get("category"):
            parts.append(f"Kategori: {product['category']}")
        if product.get("attributes"):
            parts.append("Özellikler: " + "; ".join(product["attributes"]))
        if product.get("variants"):
            rows = []
            for v in product["variants"]:
                state = "stokta" if v["in_stock"] and v.get("on_sale", True) else "stokta yok"
                rows.append(f"{v['label']} ({state})")
            parts.append("Seçenekler: " + "; ".join(rows))
        if product.get("description"):
            parts.append(f"Açıklama: {product['description']}")
    else:
        parts.append("(Ürün detayı alınamadı.)")
    return "ÜRÜN BİLGİSİ\n" + "\n".join(parts) + f"\n\nMÜŞTERİ SORUSU:\n{question['text']}"


_PHONE = re.compile(r"(?:\+?90[\s-]?)?\(?0?5\d{2}\)?[\s-]?\d{3}[\s-]?\d{2}[\s-]?\d{2}")
_URL = re.compile(r"(?:https?://|www\.)\S+|\b\S+\.(?:com|net|org|com\.tr|shop|store|link)\b", re.I)
_EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.]+\b")
_OFFSITE = re.compile(r"\b(whats\s?app|wp\s|instagram|insta\b|telegram|dm\b|facebook|tiktok)", re.I)


def policy_problems(text: str) -> list[str]:
    problems = []
    if _PHONE.search(text):
        problems.append("telefon numarası")
    if _EMAIL.search(text):
        problems.append("e-posta")
    if _URL.search(text):
        problems.append("link")
    if _OFFSITE.search(text):
        problems.append("Trendyol dışı kanal")
    return problems


def parse(raw: str) -> Draft:
    match = re.search(r"\{.*\}", raw or "", re.DOTALL)
    data = None
    if match:
        try:
            data = json.loads(match.group(0))
        except ValueError:
            data = None
    if not isinstance(data, dict):
        return Draft("", False, "Yapay zekâ geçerli bir cevap üretemedi, elle yazman gerekiyor.")
    if not isinstance(data.get("answer"), str):
        return Draft("", False, "Yapay zekâ geçersiz cevap türü üretti, elle yazman gerekiyor.")
    answer = re.sub(r"\s+", " ", data["answer"]).strip()
    confident = data.get("confident") is True
    note = str(data.get("note") or "").strip()[:300]
    return check(Draft(answer, confident, note))


def check(draft: Draft) -> Draft:
    """Enforce Trendyol's length limits and keep off-platform contact details out of auto answers."""
    notes = [draft.note] if draft.note else []
    confident = draft.confident
    answer = draft.answer[:MAX_ANSWER]
    if len(draft.answer) > MAX_ANSWER:
        confident = False
        notes.append(f"Cevap {MAX_ANSWER} karakterden uzun; kısaltıldı")
    if len(answer) < MIN_ANSWER:
        confident = False
        notes.append(f"Cevap {MIN_ANSWER} karakterden kısa")
    problems = policy_problems(answer)
    if problems:
        confident = False
        notes.append("Kontrol et: cevapta " + ", ".join(problems) + " var (Trendyol kuralı)")
    return Draft(answer, confident, " · ".join(notes)[:300])


def requires_manual_review(question: str) -> bool:
    """Conservative deterministic guard, independent of model confidence."""
    import unicodedata
    text = unicodedata.normalize("NFKC", question).replace("İ", "i").replace("I", "ı").lower()
    return bool(re.search(r"\b(?:iade|şikayet|şikâyet|kırık|bozuk|hasar|avukat|mahkeme|alerji|zehir|iptal|dolandır)\w*", text))
