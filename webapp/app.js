(() => {
  "use strict";

  const tg = window.Telegram && window.Telegram.WebApp;
  const inTelegram = Boolean(tg && tg.initData);
  const $ = (id) => document.getElementById(id);
  const el = (tag, cls, text) => {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined) node.textContent = text;
    return node;
  };
  const TOKEN_KEY = "sorupilot.session";
  const storage = {
    get() { try { return localStorage.getItem(TOKEN_KEY) || ""; } catch (_) { return ""; } },
    set(v) { try { localStorage.setItem(TOKEN_KEY, v); } catch (_) { /* this page only */ } },
    clear() { try { localStorage.removeItem(TOKEN_KEY); } catch (_) { /* ignore */ } },
  };
  let session = storage.get();
  let state = null;
  let botUsername = "";

  const TEMPLATES = {
    giyim: "Kargo: Siparişler 1-3 iş günü içinde kargoya verilir.\nİade: Teslimattan itibaren 14 gün içinde ücretsiz iade. Ürün kullanılmamış ve etiketi üzerinde olmalı.\nBeden: Kalıplarımız standarttır. İki beden arasında kalırsanız bir büyük beden öneririz. Ölçüler ürün görselindeki beden tablosunda.\nKumaş ve yıkama: Ürün açıklamasındaki bilgiye göre cevap ver; yazmıyorsa kontrol edip döneceğimizi söyle.\nStok: Bedeni görünmeyen ürün tükenmiştir; yeniden gelme tarihi için söz verme.",
    ayakkabi: "Kargo: Siparişler 1-3 iş günü içinde kargoya verilir.\nİade: Teslimattan itibaren 14 gün içinde ücretsiz iade. Ürün giyilmemiş olmalı ve kutusuyla gönderilmeli.\nNumara: Kalıplarımız standarttır, her zamanki numaranızı alabilirsiniz. Geniş ayak için bir büyük numara öneririz.\nMalzeme: Ürün açıklamasındaki bilgiye göre cevap ver.\nDeğişim: Numara değişimi iade ve yeni sipariş şeklinde yapılır.",
    elektronik: "Kargo: Siparişler 1-2 iş günü içinde kargoya verilir.\nGaranti: Ürünlerimiz 2 yıl garantilidir, fatura ürünle birlikte gönderilir.\nİade: Teslimattan itibaren 14 gün içinde iade. Kutu ve aksesuarlar eksiksiz olmalı.\nUyumluluk: Ürün açıklamasında yazmayan bir uyumluluk için kesin cevap verme; kontrol edip döneceğimizi söyle.\nKurulum: Kurulum hizmetimiz yoktur.",
    kozmetik: "Kargo: Siparişler 1-2 iş günü içinde kargoya verilir.\nİade: Hijyen nedeniyle ambalajı açılmış ürünler iade alınamaz; açılmamış ürünler 14 gün içinde iade edilebilir.\nSon kullanma tarihi: Gönderdiğimiz ürünlerin son kullanma tarihi en az 12 ay ileridir.\nOrijinallik: Tüm ürünlerimiz orijinal ve faturalıdır.\nSağlık: Alerji, hamilelik ya da cilt hastalığı sorularında tavsiye verme; doktora danışmalarını öner.",
    ev: "Kargo: Siparişler 1-3 iş günü içinde kargoya verilir.\nİade: Teslimattan itibaren 14 gün içinde ücretsiz iade. Ürün kullanılmamış ve orijinal ambalajında olmalı.\nÖlçüler: Ürün açıklamasındaki ölçülere göre cevap ver; yazmıyorsa kontrol edip döneceğimizi söyle.\nMontaj: Kurulum kılavuzu kutudan çıkar, montaj hizmetimiz yoktur.\nHasar: Kargoda hasar gören ürün için teslimatta tutanak tutulmasını ve bize yazılmasını iste.",
  };

  const STEPS = [
    ["chat", "Botla sohbeti başlat", "Onay mesajları Telegram'a gelir.", null],
    ["connect", "Trendyol mağazanı bağla", "Entegrasyon bilgileri, 1 dakika.", "setup"],
    ["rules", "Mağaza kurallarını yaz", "Kargo, iade, beden… Hazır şablon var.", "setup"],
    ["try", "Örnek bir soru dene", "Cevabı Trendyol'a göndermeden gör.", "try"],
    ["live", "Taramayı başlat", "Yeni sorular Telegram'a düşmeye başlar.", "setup"],
  ];

  const STATUS = { pending: "Onay bekliyor", sending: "Gönderiliyor", answered: "Yayınlandı",
    auto_answered: "Yayınlandı (otomatik)", submitted: "Gönderildi · teyit bekleniyor",
    submitted_auto: "Otomatik gönderildi · teyit bekleniyor", unverified: "Yayın doğrulanamadı",
    skipped: "Atlandı", failed: "Gönderilemedi" };

  function authHeaders() {
    if (inTelegram) return { "X-Telegram-Init-Data": tg.initData };
    return session ? { Authorization: `Bearer ${session}` } : {};
  }

  async function api(path, options = {}) {
    const response = await fetch(path, { ...options,
      headers: { "Content-Type": "application/json", ...authHeaders() } });
    const body = await response.json().catch(() => ({}));
    if (response.status === 401 && !inTelegram && path !== "/api/auth/telegram") {
      session = ""; storage.clear(); showLogin(body.detail);
      throw new Error(body.detail || "Giriş yapman gerekiyor.");
    }
    if (!response.ok) {
      throw new Error((Array.isArray(body.detail) ? "Girilen değerleri kontrol et." : body.detail)
        || "Bir şeyler ters gitti. Tekrar dene.");
    }
    return body;
  }

  function toast(message) {
    const node = $("toast");
    node.textContent = message; node.hidden = false;
    clearTimeout(toast.t); toast.t = setTimeout(() => { node.hidden = true; }, 3500);
  }

  async function busy(button, fn) {
    button.disabled = true;
    try { await fn(); } catch (err) { toast(err.message); } finally { button.disabled = false; }
  }

  // ---------------------------------------------------------------- login
  async function showLogin(message) {
    $("app").hidden = true; $("login").hidden = false;
    $("login-error").textContent = message || "";
    const pub = await fetch("/api/public").then((r) => r.json()).catch(() => ({}));
    if (!pub.bot_username) { $("login-error").textContent = "Panel Telegram içinden açılmalı."; return; }
    const box = $("login-widget");
    box.innerHTML = "";
    const script = document.createElement("script");
    script.async = true;
    script.src = "https://telegram.org/js/telegram-widget.js?22";
    script.dataset.telegramLogin = pub.bot_username;
    script.dataset.size = "large";
    script.dataset.onauth = "onTelegramAuth(user)";
    box.appendChild(script);
  }

  window.onTelegramAuth = async (user) => {
    try {
      const res = await api("/api/auth/telegram", { method: "POST", body: JSON.stringify(user) });
      session = res.token; storage.set(session); start();
    } catch (err) { $("login-error").textContent = err.message; }
  };

  // ---------------------------------------------------------------- rendering
  function renderOnboarding() {
    const steps = state.steps || {};
    const done = STEPS.filter(([key]) => steps[key]).length;
    const box = $("onboard");
    box.hidden = done === STEPS.length;
    if (box.hidden) return;
    $("onboard-count").textContent = `${done}/${STEPS.length}`;
    $("onboard-bar").style.width = `${(done / STEPS.length) * 100}%`;
    const list = $("onboard-steps");
    list.innerHTML = "";
    let nextMarked = false;
    STEPS.forEach(([key, title, hint, tab], i) => {
      const li = el("li");
      const isNext = !steps[key] && !nextMarked;
      if (steps[key]) li.classList.add("done");
      if (isNext) { li.classList.add("next"); nextMarked = true; }
      const label = el("div", "label");
      label.append(el("b", "", title), el("div", "muted small", hint));
      li.append(el("span", "mark", steps[key] ? "✓" : String(i + 1)), label);
      if (isNext) {
        const go = el("button", "primary", "Yap");
        go.onclick = () => {
          if (key === "chat") {
            if (inTelegram && tg.close) tg.close();
            else if (botUsername) window.open(`https://t.me/${botUsername}?start=panel`, "_blank", "noopener");
            return;
          }
          if (key === "live") { $("toggle-active").click(); return; }
          show(tab);
          const target = { connect: "connect-form", rules: "rules-template", try: "try-form" }[key];
          if (target) {
            $(target).scrollIntoView({ behavior: "smooth", block: "center" });
            if (key === "rules") $("rules-template").focus({ preventScroll: true });
            if (key === "connect") { const f = $("connect-form").elements.seller_id; if (f) f.focus({ preventScroll: true }); }
          }
        };
        li.append(go);
      }
      list.append(li);
    });
  }

  function renderPlan() {
    const plan = $("plan-box");
    plan.innerHTML = "";
    plan.append(el("h3", "", "Abonelik"));
    const line = { paid: `Aboneliğin aktif. Kalan: ${state.days_left} gün.`,
      trial: `Ücretsiz denemedesin. Kalan: ${state.days_left} gün.`,
      expired: "Süren doldu, yeni sorular taranmıyor.",
      none: "Mağazanı bağladığında ücretsiz deneme başlar." }[state.plan];
    plan.append(el("p", "", line), el("p", "", `Fiyat: ${state.price_text}`));
    if (state.stars_price) {
      const buy = el("button", "primary stars",
        state.plan === "paid" ? "⭐ Aboneliği yönet" : `⭐ ${state.stars_price} Yıldız ile abone ol`);
      buy.onclick = () => busy(buy, subscribe);
      plan.append(buy, el("p", "muted small",
        "Her ay otomatik yenilenir. İptal: Telegram → Ayarlar → Yıldızlarım → Abonelikler."));
    }
    if (state.payment_text) plan.append(el("p", "muted small", `Havale/EFT: ${state.payment_text}`));
    if (state.payments && state.payments.length) {
      const list = el("ul", "paylist");
      for (const p of state.payments) {
        const li = el("li");
        li.append(el("span", "", new Date(p.created_at * 1000).toLocaleDateString("tr-TR")),
          el("span", "", `${p.amount} ${p.currency === "XTR" ? "⭐" : p.currency}${p.refunded ? " · iade" : ""}`));
        list.append(li);
      }
      plan.append(el("b", "small", "Ödemeler"), list);
    }
    const history = el("button", "ghost", "Abonelik detayları ve ödeme geçmişi");
    history.onclick = () => busy(history, async () => {
      const data = await api("/api/billing");
      const details = el("div", "card");
      const date = value => value ? new Date(value * 1000).toLocaleString("tr-TR") : "—";
      details.append(el("p", "", "Ücretli erişim bitişi: " + date(data.paid_until)),
        el("p", "", "Deneme bitişi: " + date(data.trial_until)));
      for (const p of data.payments) details.append(el("p", "small", date(p.created_at) + " · " + p.amount + " " + p.currency + (p.refunded ? " · İade" : "")));
      if (!data.payments.length) details.append(el("p", "muted", "Ödeme kaydı yok."));
      history.replaceWith(details);
    });
    plan.append(history);
    const support = state.support_username || "SiyahKare";
    const help = el("p", "muted small");
    const a = el("a", "", `@${support}`);
    a.href = `https://t.me/${support}`; a.target = "_blank"; a.rel = "noopener";
    const terms = el("a", "", "Şartlar ve iade");
    terms.href = "/sartlar"; terms.target = "_blank";
    help.append("Ödeme sorunu: ", a, " · ", terms);
    plan.append(help);
    if (state.is_admin) {
      const admin = el("button", "ghost", "SiyahKare · Yönetici metrikleri");
      admin.onclick = () => busy(admin, async () => {
        const data = await api("/api/admin/metrics");
        const panel = el("div", "card");
        panel.append(el("h3", "", "SaaS Control Center"));
        for (const [key, label] of [["total","Toplam hesap"],["connected","Bağlı mağaza"],["active","Aktif tarama"],["paid","Ücretli"],["trial","Deneme"]]) {
          panel.append(el("p", "", label + ": " + data.accounts[key]));
        }
        panel.append(el("h4", "", "Son 30 gün · Ödemeler"));
        for (const p of data.payments) panel.append(el("p", "", p.currency + ": " + p.gross + " brüt / " + p.refunded + " iade"));
        panel.append(el("h4", "", "Son 30 gün · Sorular"));
        for (const q of data.questions) panel.append(el("p", "", (STATUS[q.status] || q.status) + ": " + q.count));
        admin.replaceWith(panel);
      });
      plan.append(admin);
    }
  }

  async function subscribe() {
    if (state.plan === "paid") {
      toast("Yönetim ve iptal: Telegram → Ayarlar → Yıldızlarım → Abonelikler.");
      return;
    }
    const { invoice_link: link } = await api("/api/subscribe", { method: "POST" });
    if (inTelegram && tg.openInvoice) {
      tg.openInvoice(link, (status) => {
        if (status === "paid") { toast("Teşekkürler! Abonelik başlatılıyor…"); setTimeout(refresh, 2500); }
        else if (status === "failed") toast("Ödeme tamamlanamadı.");
      });
    } else {
      window.open(link, "_blank", "noopener");
      toast("Ödeme Telegram'da açıldı. Tamamlayınca bu sayfayı yenile.");
    }
  }

  async function refresh() {
    try { render(await api("/api/me")); } catch (err) { toast(err.message); }
  }

  function render(next) {
    state = next;
    const badge = { paid: "Abone", trial: `Deneme · ${state.days_left} gün`, expired: "Süre doldu", none: "Kurulum" };
    $("plan-badge").textContent = badge[state.plan] || "";

    const status = $("status");
    status.innerHTML = "";
    for (const [num, label] of [[state.week.answered, "yayınlandı (7 gün)"], [state.week.auto, "otomatik"],
      [state.week.pending, "onay bekliyor"], [state.week.submitted, "yayın teyidi bekliyor"]]) {
      const cell = el("div");
      cell.append(el("div", "num", String(num)), el("div", "label", label));
      status.append(cell);
    }
    const alerts = [];
    if (!state.connected) alerts.push("Başlamak için Mağaza sekmesinden Trendyol bağlantısını yap.");
    if (state.connected && !state.chat_ready) alerts.push("Onay mesajlarını alabilmek için botla sohbette /start yaz.");
    if (state.last_error) alerts.push(state.last_error);
    if (state.plan === "expired") alerts.push("Süren doldu, yeni sorular taranmıyor. Abonelik sekmesinden devam et.");
    for (const text of alerts) status.append(el("div", "alert", text));

    $("connected-box").hidden = !state.connected;
    $("connect-fields").hidden = state.connected;
    $("seller-id").textContent = state.seller_id;

    const form = $("settings-form");
    if (!form.dataset.dirty) {
      for (const name of ["store_name", "mode", "rules", "tone", "signature"]) form.elements[name].value = state[name] || "";
    }
    $("active-text").textContent = state.active
      ? "Açık: yeni sorular birkaç dakikada bir kontrol ediliyor."
      : "Kapalı: yeni soru taranmıyor.";
    $("toggle-active").textContent = state.active ? "Durdur" : "Başlat";
    $("toggle-active").disabled = !state.connected;

    renderPlan();
    renderOnboarding();
  }

  function renderQuestions(rows) {
    const list = $("question-list");
    list.innerHTML = "";
    if (!rows.length) {
      list.append(el("div", "empty", state && state.connected
        ? "Henüz soru yok. Yeni sorular geldikçe burada ve Telegram'da görünecek."
        : "Önce Mağaza sekmesinden Trendyol'u bağla."));
      return;
    }
    for (const q of rows) {
      const card = el("div", "q");
      const meta = el("div", "meta");
      const legacy = ["answered", "auto_answered"].includes(q.status) && !q.publication_confirmed;
      const label = legacy ? "Eski kayıt · teyit yok" : (STATUS[q.status] || q.status);
      meta.append(el("span", "", q.product_name || "Ürün"), el("span", `pill ${q.status}`, label));
      card.append(meta, el("div", "text", q.text));
      const answer = q.final_answer || q.draft;
      if (answer) card.append(el("div", "draft", answer));
      if (q.status === "pending" && q.note) card.append(el("div", "note", `⚠️ ${q.note}`));
      if (q.error) card.append(el("div", "note", q.error));
      if (q.status === "pending") {
        const actions = el("div", "actions");
        const send = el("button", "primary", "Gönder");
        send.disabled = !q.draft || q.revision_required;
        send.onclick = () => busy(send, async () => {
          await api(`/api/questions/${q.id}/send`, { method: "POST", body: "{}" });
          toast("Gönderildi. Trendyol yayın onayı bekleniyor."); loadQuestions();
        });
        const edit = el("button", "", "Düzenle");
        edit.onclick = () => {
          const area = el("textarea"); area.rows = 4; area.value = q.draft || ""; area.maxLength = 2000;
          const save = el("button", "primary", "Düzenleyip gönder");
          save.onclick = () => busy(save, async () => {
            await api(`/api/questions/${q.id}/send`, { method: "POST", body: JSON.stringify({ text: area.value }) });
            toast("Gönderildi. Trendyol yayın onayı bekleniyor."); loadQuestions();
          });
          const templates = el("select");
          const first = el("option", "", "Hazır cevap seç…"); first.value = ""; templates.append(first);
          Promise.all([api("/api/templates"), api("/api/templates/suggest?question_id=" + encodeURIComponent(q.id))]).then(([all, suggested]) => {
            const recommended = new Set(suggested.map(r => r.title));
            const rows = [...suggested, ...all.filter(r => !recommended.has(r.title))];
            rows.forEach((r, i) => { const option = el("option", "", (recommended.has(r.title) ? "Önerilen · " : "") + r.title); option.value = String(i + 1); templates.append(option); });
            templates.onchange = () => { if (templates.value) area.value = rows[Number(templates.value) - 1].answer; };
          }).catch(err => toast(err.message));
          const remember = el("button", "ghost", "Şablon olarak kaydet");
          remember.onclick = () => busy(remember, async () => {
            const title = window.prompt("Şablon adı");
            if (!title) return;
            await api("/api/templates", {method: "PUT", body: JSON.stringify({title, answer: area.value})});
            toast("Şablon kaydedildi.");
          });
          actions.replaceWith(templates, area, remember, save);
          area.focus();
        };
        const skip = el("button", "", "Atla");
        skip.onclick = () => busy(skip, async () => {
          await api(`/api/questions/${q.id}/skip`, { method: "POST" }); loadQuestions();
        });
        actions.append(send, edit, skip);
        card.append(actions);
      }
      if (q.web_url) {
        const link = el("a", "small muted", "Ürün sayfası ↗");
        link.href = q.web_url; link.target = "_blank"; link.rel = "noopener";
        card.append(link);
      }
      list.append(card);
    }
  }

  async function loadQuestions() {
    try { renderQuestions(await api("/api/questions")); } catch (err) { toast(err.message); }
  }

  let analyticsRequest = 0;
  async function loadAnalytics() {
    const request = ++analyticsRequest;
    const days = $("analytics-days").value;
    const summary = $("analytics-summary"), daily = $("analytics-daily"), products = $("analytics-products");
    summary.textContent = "Yükleniyor…";
    daily.replaceChildren(); products.replaceChildren();
    try {
      const [data, productData, intentData, weekly, usage] = await Promise.all([
        api("/api/analytics?days=" + days), api("/api/analytics/products?days=" + days), api("/api/analytics/intents?days=" + days), api("/api/analytics/weekly"), api("/api/analytics/ai-usage?days=" + days)
      ]);
      if (request !== analyticsRequest) return;
      summary.replaceChildren();
      const totals = data.totals;
      for (const [label, value] of [["Soru", totals.questions], ["Cevaplanan", totals.answered],
        ["Bekleyen", totals.pending], ["Hata", totals.failed], ["Cevap oranı", totals.answer_rate + "%"]]) {
        const row = el("div", "row between");
        row.append(el("span", "", label), el("b", "", String(value)));
        summary.append(row);
      }
      summary.append(el("h3", "", "AI kullanımı"));
      for (const model of usage.models) {
        summary.append(el("p", "", model.provider + " / " + model.model + ": " + model.calls + " çağrı · " + (model.input_tokens ?? "—") + " giriş / " + (model.output_tokens ?? "—") + " çıkış token"));
        if (model.measured_calls !== model.calls) summary.append(el("p", "muted small", "Bazı çağrılarda token bilgisi eksik."));
      }
      if (!usage.models.length) summary.append(el("p", "muted small", "Ölçülmüş kullanım yok."));
      summary.append(el("p", "muted small", usage.cost_usd == null ? "USD maliyeti için fiyat veya kullanım bilgisi eksik." : "Tahmini API maliyeti: $" + usage.cost_usd));
      summary.append(el("h3", "", "Haftalık performans"));
      summary.append(el("p", "", "Son 7 gün: " + weekly.current.questions + " soru · Önceki 7 gün: " + weekly.previous.questions));
      summary.append(el("p", "", "Soru farkı: " + weekly.question_delta + " · Cevap oranı: %" + weekly.answer_rate));
      summary.append(el("p", "muted small", weekly.note));
      summary.append(el("h3", "", "Müşteri talep kategorileri"));
      const labels = {shipping:"Kargo", returns:"İade", size:"Beden", stock:"Stok", price:"Fiyat", warranty:"Garanti", product:"Ürün", other:"Diğer"};
      for (const [key, count] of Object.entries(intentData.counts).sort((a,b) => b[1]-a[1])) {
        if (!count) continue;
        const row = el("div", "row between");
        row.append(el("span", "", labels[key] || key), el("b", "", String(count)));
        summary.append(row);
      }
      summary.append(el("p", "muted small", "Bir soru birden fazla kategoriye girebilir." + (intentData.truncated ? " Son 5000 soru analiz edildi." : "")));
      const max = Math.max(1, ...data.daily.map(r => r.questions));
      for (const r of data.daily) {
        const row = el("div", "analytics-row");
        const bar = el("progress"); bar.max = max; bar.value = r.questions;
        bar.setAttribute("aria-label", r.day + ": " + r.questions + " soru");
        row.append(el("span", "small", r.day), bar, el("b", "", String(r.questions)));
        daily.append(row);
      }
      if (!data.daily.length) daily.append(el("p", "muted", "Bu dönemde soru yok."));
      for (const r of productData.products) {
        const item = el("div", "q");
        item.append(el("b", "", r.product), el("p", "muted small",
          r.questions + " soru · " + r.answered + " cevap · " + r.pending + " bekleyen"));
        products.append(item);
      }
      if (!productData.products.length) products.append(el("p", "muted", "Ürün verisi yok."));
    } catch (err) {
      if (request === analyticsRequest) summary.textContent = err.message;
    }
  }

  async function exportQuestions() {
    const response = await fetch("/api/questions/export.csv", {headers: authHeaders(), cache: "no-store"});
    if (!response.ok) throw new Error("Rapor indirilemedi. Oturumunu kontrol et.");
    const url = URL.createObjectURL(await response.blob());
    const link = el("a"); link.href = url; link.download = "sorupilot-questions.csv";
    document.body.append(link); link.click(); link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 30000);
  }

  async function loadKnowledge() {
    const list = $("knowledge-list");
    try {
      const rows = await api("/api/knowledge");
      list.replaceChildren();
      if (!rows.length) list.append(el("p", "muted", "Henüz bilgi kaydı yok."));
      for (const row of rows) {
        const card = el("div", "card");
        const edit = el("button", "ghost", "Düzenle");
        edit.onclick = () => {
          const form = $("knowledge-form");
          form.elements.title.value = row.title;
          form.elements.facts.value = row.facts;
          form.elements.title.focus();
        };
        const remove = el("button", "ghost danger", "Sil");
        remove.onclick = () => busy(remove, async () => {
          if (!window.confirm("Bilgi kaydı silinsin mi?")) return;
          await api("/api/knowledge?title=" + encodeURIComponent(row.title), {method:"DELETE"});
          await loadKnowledge();
        });
        card.append(el("h3", "", row.title), el("p", "", row.facts), edit, remove);
        list.append(card);
      }
    } catch (err) { list.textContent = err.message; }
  }

  function show(view) {
    for (const name of ["questions", "analytics", "knowledge", "setup", "try", "plan"]) $(`view-${name}`).hidden = name !== view;
    document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("active", t.dataset.tab === view));
    if (view === "questions") loadQuestions();
    if (view === "analytics") loadAnalytics();
    if (view === "knowledge") loadKnowledge();
  }

  // ---------------------------------------------------------------- actions
  function bind() {
    $("knowledge-form").onsubmit = event => {
      event.preventDefault();
      const form = event.target;
      busy(form.querySelector("button[type=submit]"), async () => {
        await api("/api/knowledge", {method:"PUT", body:JSON.stringify({title:form.elements.title.value, facts:form.elements.facts.value})});
        form.reset();
        await loadKnowledge();
        toast("Bilgi kaydedildi.");
      });
    };
    $("analytics-days").onchange = loadAnalytics;
    $("analytics-refresh").onclick = loadAnalytics;
    $("analytics-export").onclick = (e) => busy(e.target, exportQuestions);
    document.querySelectorAll(".tab").forEach((tab) => { tab.onclick = () => show(tab.dataset.tab); });

    $("connect-form").onsubmit = (event) => {
      event.preventDefault();
      const f = event.target;
      busy(f.querySelector("button[type=submit]"), async () => {
        const res = await api("/api/connect", { method: "POST", body: JSON.stringify({
          seller_id: f.elements.seller_id.value, api_key: f.elements.api_key.value,
          api_secret: f.elements.api_secret.value }) });
        f.elements.api_key.value = ""; f.elements.api_secret.value = "";
        render(res);
        toast(`Bağlandı ✅ Cevap bekleyen soru: ${res.waiting_now}`);
      });
    };
    $("reconnect").onclick = () => { $("connect-fields").hidden = false; };
    $("disconnect").onclick = (e) => busy(e.target, async () => {
      if (!window.confirm("Trendyol bağlantısı ve kayıtlı API bilgileri silinsin mi?")) return;
      render(await api("/api/disconnect", { method: "POST" }));
    });

    const settings = $("settings-form");
    settings.oninput = () => { settings.dataset.dirty = "1"; };
    $("rules-template").onchange = (e) => {
      const text = TEMPLATES[e.target.value];
      if (!text) return;
      const rules = settings.elements.rules;
      if (rules.value.trim() && !window.confirm("Mevcut kuralların şablonla değiştirilsin mi?")) { e.target.value = ""; return; }
      rules.value = text;
      settings.dataset.dirty = "1";
      $("template-hint").hidden = false;
      rules.focus();
    };
    settings.onsubmit = (event) => {
      event.preventDefault();
      const f = event.target;
      busy(f.querySelector("button[type=submit]"), async () => {
        const body = {};
        for (const name of ["store_name", "mode", "rules", "tone", "signature"]) body[name] = f.elements[name].value;
        delete f.dataset.dirty;
        render(await api("/api/settings", { method: "PUT", body: JSON.stringify(body) }));
        toast("Kaydedildi.");
      });
    };

    $("toggle-active").onclick = (e) => busy(e.target, async () => {
      render(await api("/api/active", { method: "POST", body: JSON.stringify({ active: !state.active }) }));
    });

    $("check-now").onclick = (e) => busy(e.target, async () => {
      const res = await api("/api/check-now", { method: "POST" });
      render(res);
      toast(res.new_questions ? `${res.new_questions} yeni soru bulundu.` : "Yeni soru yok.");
      loadQuestions();
    });

    $("try-form").onsubmit = (event) => {
      event.preventDefault();
      const f = event.target;
      busy(f.querySelector("button[type=submit]"), async () => {
        const res = await api("/api/try", { method: "POST", body: JSON.stringify({
          question: f.elements.question.value, product_main_id: f.elements.product_main_id.value }) });
        const box = $("try-result");
        box.hidden = false;
        box.textContent = (res.answer || "(cevap üretilemedi)")
          + `\n\n${res.confident ? "✅ Otomatik modda kendisi gönderirdi." : "⚠️ Onayına gelirdi."}`
          + (res.note ? `\nNot: ${res.note}` : "")
          + (f.elements.product_main_id.value && !res.product_found ? "\nÜrün bulunamadı, sadece kurallar kullanıldı." : "");
        if (res.quality) {
          box.append(el("p", "small", "Kural bazlı kalite puanı: " + res.quality.score + "/100"));
          box.append(el("p", "muted small", "Bu puan doğruluk garantisi değildir."));
        }
        if (!state.steps.try) refresh();
      });
    };
  }

  async function start() {
    $("login").hidden = true;
    fetch("/api/public").then((r) => r.json()).then((p) => { botUsername = p.bot_username || ""; }).catch(() => {});
    try {
      render(await api("/api/me"));
      $("app").hidden = false;
      show(state.connected ? "questions" : "setup");
    } catch (err) {
      if (inTelegram) toast(err.message);
    }
  }

  if (tg) { tg.ready(); tg.expand(); }
  bind();
  if (inTelegram || session) start(); else showLogin();
})();
