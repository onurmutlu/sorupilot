# SoruPilot

Trendyol müşteri sorularına yapay zekâ ile cevap taslağı yazar, satıcı Telegram'dan tek tuşla onaylar.

**Akış:** Trendyol'da yeni soru → SoruPilot 2 dakikada bir tarar → ürün bilgisi + mağaza kurallarıyla Claude taslak
yazar → Telegram'a `✅ Gönder / ✏️ Düzenle / ⏭ Atla` butonlarıyla gelir → onaylanınca Trendyol'da yayınlanır.
Otomatik modda emin olduğu basit soruları kendisi gönderir; şikâyet/iade/sağlık gibi konular her zaman onaya düşer.

## Neler var

| Dosya | Ne yapar |
|---|---|
| `app/trendyol.py` | Trendyol Partner API: Basic Auth + zorunlu `User-Agent: {satıcıId} - SiyahKare`, soru çekme (`/integration/qna/.../questions/filter`), cevap gönderme (`.../questions/{id}/answers`), ürün bilgisi (`/integration/product/.../products/approved`) |
| `app/assistant.py` | Prompt, JSON çıktı ayrıştırma, 10–2000 karakter kuralı, telefon/link/e-posta/WhatsApp filtresi |
| `app/service.py` | Tarama döngüsü, onay butonları, düzenleme akışı, deneme süresi, admin komutları |
| `app/crypto.py` | Satıcı API anahtarları veritabanında şifreli (Fernet) |
| `webapp/` | Satış sayfası (`/`) ve satıcı paneli (`/app`, Telegram Mini App + web girişi) |

Trendyol sorular için webhook sunmuyor, bu yüzden periyodik tarama yapılıyor (`POLL_INTERVAL`, varsayılan 120 sn).

## Kurulum (Railway, ~15 dk)

1. **Bot:** @BotFather → `/newbot` → token'ı al. `/setdomain` ile panel adresini ekle (web girişi için).
2. **Anahtar üret:**
   ```bash
   pip install -r requirements.txt
   python -m app.cli keygen          # ENCRYPTION_KEY — bir kez üret, ASLA değiştirme
   python -c "import secrets;print(secrets.token_urlsafe(32))"   # WEBHOOK_SECRET
   ```
3. **Railway:** New Project → GitHub repo `onurmutlu/sorupilot` → Variables'a `.env.example`'daki değerleri gir.
   Settings → Networking → Generate Domain → bu adresi `WEBAPP_URL` yap.
   **Volume ekle**, mount path `/srv/data` (yoksa her deploy'da veritabanı silinir).
4. **Telegram'ı bağla:** Railway shell'de ya da yerelde aynı env ile:
   ```bash
   python -m app.cli setup
   ```
5. Bota `/start` yaz → Paneli aç → Trendyol bilgilerini gir → kuralları yaz.

### Kendi bilgisayarında denemek

```bash
cp .env.example .env   # TELEGRAM_MODE=polling yap, WEBAPP_URL için cloudflared tunnel adresi kullan
set -a; . ./.env; set +a
uvicorn app.main:app --factory --port 8000
```

### Trendyol bilgilerini tek başına test etmek

```bash
python -m app.cli trendyol SATICI_ID API_KEY API_SECRET
```

## Satış ve ödeme

- Mağaza bağlanınca `TRIAL_DAYS` gün (varsayılan 7) ücretsiz deneme başlar; sana Telegram'dan bildirim gelir.
- Deneme bitince satıcıya `PAYMENT_TEXT` (IBAN / ödeme linki) gönderilir, tarama durur.
- Ödeme gelince bota: `/uzat <kullanıcı_id> 30` · tüm mağazalar: `/liste` (sadece `ADMIN_IDS`).

## Test

```bash
pip install -r requirements-dev.txt && pytest -q
```
