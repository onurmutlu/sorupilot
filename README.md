# SoruPilot

Trendyol müşteri sorularına yapay zekâ ile cevap taslağı yazar, satıcı Telegram'dan tek tuşla onaylar.

> Bir [SiyahKare](https://siyahkare.com) ürünü · Durum: geliştiriliyor · [Site](https://sorupilot.siyahkare.com) · [Ürün sayfası](https://siyahkare.com/#/products/sorupilot)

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
   python -m app.cli setup     # webhook + ödeme güncellemeleri + Panel butonu + komutlar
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
python -m app.cli trendyol SATICI_ID  # Anahtarlar terminalde görünmeden sorulur
```

## Satış ve ödeme

- Mağaza bağlanınca `TRIAL_DAYS` gün (varsayılan 7) ücretsiz deneme başlar; sana Telegram'dan bildirim gelir.
- **Telegram Yıldızları (otomatik):** `STARS_PRICE` doluysa satıcı panelden ya da `/abonelik` ile aylık abone olur.
  Telegram her ay otomatik yeniler, ödeme gelince abonelik kendiliğinden uzar ve sana `💰` bildirimi düşer.
  Satıcı iptali Telegram → Ayarlar → Yıldızlarım'dan yapar. Kazanılan Yıldızları @BotFather → Bot → Balance'tan
  (Fragment üzerinden) çekersin.
- **Havale/EFT (elle):** `PAYMENT_TEXT` gösterilir; ödeme gelince `/uzat <kullanıcı_id> 30`.
- Deneme ya da abonelik bitince tarama durur, satıcıya ödeme seçenekleri gönderilir.

Admin komutları (sadece `ADMIN_IDS`): `/liste` · `/gelir` (7/30 gün gelir, abone sayısı) ·
`/uzat <id> <gün>` · `/iade <id> <charge_id>` (Yıldız iadesi; charge_id `💰` bildiriminde yazar).
Satıcı komutları: `/panel` · `/durum` · `/abonelik` · `/paysupport` (Telegram ödeme kuralı gereği zorunlu).

## Satış sitesi ve yasal sayfalar

`/` satış sayfası · `/app` panel · `/gizlilik` KVKK aydınlatma metni · `/sartlar` kullanım şartları ve iade.
Yasal metinlerdeki unvan ve iletişim bilgileri `OPERATOR_NAME`, `CONTACT_EMAIL`, `SUPPORT_USERNAME`'den gelir.
Şirket kurulunca unvanı güncelle; yayına almadan önce bir hukukçuya okutman önerilir.
Soru geçmişi 12 aydan sonra otomatik silinir (gizlilik metnindeki taahhüt).

## Onboarding

Panel ilk açılışta 5 adımlı kurulum kartı gösterir (bot sohbeti → Trendyol bağlantısı → kurallar → deneme → tarama)
ve hepsi tamamlanınca kaybolur. Kurallar için 5 kategoride hazır şablon var (giyim, ayakkabı, elektronik, kozmetik, ev).

## Test

```bash
pip install -r requirements-dev.txt && pytest -q
```

### Trendyol yanıtının yayına alınma durumu

Gönderim başarılı olunca Telegram ve panel önce **Gönderildi · teyit bekleniyor**
gösterir. Sonraki mağaza taraması soruyu ID ile kontrol eder; Trendyol
`ANSWERED` döndürdüğünde ve aktif yanıt ID'si bizim gönderimimizle eşleştiğinde
**Yayınlandı** sayılır. Bir taramada mağaza başına en çok beş gönderim kontrol
edilir. Tarama durduysa kontroller de durur; panelden **Şimdi tara** ile kontrol
edilebilir.

Trendyol aynı yanıtı reddeder ve soruyu tekrar açarsa satıcı düzenleyip yeniden
gönderebilir. SoruPilot reddedilen metni otomatik tekrar göndermez. Kimliği
eşleşmeyen dış yanıtlar ve daha eski, teyitsiz kayıtlar yayın sayısına eklenmez.

### Gerçek Trendyol test ortamı

Trendyol'dan yetkili test hesabı ve ağ çıkış IP izni almadan bu adımı başlatmayın.
Yeni bir çalışma dizini ve ayrı test botu, şifreleme anahtarı ve boş SQLite
dosyası kullanın. Canlı mağaza anahtarlarını veya mevcut veritabanını kopyalamayın.

```dotenv
TRENDYOL_ENVIRONMENT=stage
TRENDYOL_STAGE_QUESTION_ID=123456
TRENDYOL_BASE_URL=https://stageapigw.trendyol.com
LLM_PROVIDER=echo
STARS_PRICE=0
PAYMENT_TEXT=
DB_PATH=data/stage/sorupilot-stage.sqlite3
```

Stage modunda canlı Trendyol adresi, harici LLM, tahsilat ayarları ve varsayılan
üretim veritabanı yolu uygulama açılmadan reddedilir. Bu mod gerçek Telegram test
botunu kullanabilir; yalnızca yetkili test mağazasıyla ve sentetik soru ile deneyin.
Test hesabı ve IP izni hazır olunca [bir sentetik test sorusu oluştur](https://developers.trendyol.com/v2.0/docs/creating-customer-questions-in-stage-environment).
Örnekteki `123456` yerine dönen soru kimliğini gir. Pilot soru listesini taramaz;
yalnızca bu kimliği okur ve satıcı onayından sonra bu soruyu yanıtlar. Ortak test
mağazasının genel soru raporu kapalıdır. İlk olarak salt okunur bağlantı kontrolü yap:

```bash
TRENDYOL_ENVIRONMENT=stage TRENDYOL_STAGE_QUESTION_ID=123456 python -m app.cli trendyol TEST_SATICI_ID
```

Komut, Telegram veya ücretli yapay zekâ ayarı gerektirmez; bir test sorusu olup
olmadığını bildirir, soru metnini göstermez ve yanıt göndermez. Red durumunda
hesap bilgilerini ve IP iznini Satıcı Destek ile kontrol et.

Test ortamında otomatik yanıt gönderimi kapalıdır. Eski bir mağaza ayarında
otomatik mod kayıtlı olsa bile taslak, satıcı onayı olmadan gönderilmez.
Düzenle/onayla, “Gönderildi” durumunu doğrula, ardından eşleşen yayın teyidini
kontrol et. Mod kapalıysa mevcut üretim varsayılanları değişmez.

[Trendyol test hesabı ve IP izni](https://developers.trendyol.com/v2.0/docs/3-prod-stage-environments-1)
