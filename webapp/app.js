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

  const STATUS = { pending: "Onay bekliyor", sending: "Gönderiliyor", answered: "Cevaplandı",
    auto_answered: "Otomatik cevaplandı", skipped: "Atlandı", failed: "Gönderilemedi" };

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
  function render(next) {
    state = next;
    const badge = { paid: "Abone", trial: `Deneme · ${state.days_left} gün`, expired: "Süre doldu", none: "Kurulum" };
    $("plan-badge").textContent = badge[state.plan] || "";

    const status = $("status");
    status.innerHTML = "";
    for (const [num, label] of [[state.week.answered, "cevap (7 gün)"], [state.week.auto, "otomatik"],
      [state.week.pending, "bekleyen"]]) {
      const cell = el("div");
      cell.append(el("div", "num", String(num)), el("div", "label", label));
      status.append(cell);
    }
    const alerts = [];
    if (!state.connected) alerts.push("Başlamak için Mağaza sekmesinden Trendyol bağlantısını yap.");
    if (state.connected && !state.chat_ready) alerts.push("Onay mesajlarını alabilmek için botla sohbette /start yaz.");
    if (state.last_error) alerts.push(state.last_error);
    if (state.plan === "expired") alerts.push("Deneme süren doldu. Abonelik sekmesine bak.");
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

    const plan = $("plan-box");
    plan.innerHTML = "";
    plan.append(el("h3", "", "Abonelik"));
    const line = { paid: `Aboneliğin aktif. Kalan: ${state.days_left} gün.`,
      trial: `Ücretsiz denemedesin. Kalan: ${state.days_left} gün.`,
      expired: "Deneme süren doldu, yeni sorular taranmıyor.",
      none: "Mağazanı bağladığında ücretsiz deneme başlar." }[state.plan];
    plan.append(el("p", "", line), el("p", "", `Fiyat: ${state.price_text}`));
    if (state.payment_text) plan.append(el("p", "muted small", state.payment_text));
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
      meta.append(el("span", "", q.product_name || "Ürün"), el("span", `pill ${q.status}`, STATUS[q.status] || q.status));
      card.append(meta, el("div", "text", q.text));
      const answer = q.final_answer || q.draft;
      if (answer) card.append(el("div", "draft", answer));
      if (q.status === "pending" && q.note) card.append(el("div", "note", `⚠️ ${q.note}`));
      if (q.status === "failed" && q.error) card.append(el("div", "note", q.error));
      if (q.status === "pending") {
        const actions = el("div", "actions");
        const send = el("button", "primary", "Gönder");
        send.disabled = !q.draft;
        send.onclick = () => busy(send, async () => {
          await api(`/api/questions/${q.id}/send`, { method: "POST", body: "{}" });
          toast("Cevap Trendyol'a gönderildi."); loadQuestions();
        });
        const edit = el("button", "", "Düzenle");
        edit.onclick = () => {
          const area = el("textarea"); area.rows = 4; area.value = q.draft || ""; area.maxLength = 2000;
          const save = el("button", "primary", "Düzenleyip gönder");
          save.onclick = () => busy(save, async () => {
            await api(`/api/questions/${q.id}/send`, { method: "POST", body: JSON.stringify({ text: area.value }) });
            toast("Cevap Trendyol'a gönderildi."); loadQuestions();
          });
          actions.replaceWith(area, save);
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

  function show(view) {
    for (const name of ["questions", "setup", "try", "plan"]) $(`view-${name}`).hidden = name !== view;
    document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("active", t.dataset.tab === view));
    if (view === "questions") loadQuestions();
  }

  // ---------------------------------------------------------------- actions
  function bind() {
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
      });
    };
  }

  async function start() {
    $("login").hidden = true;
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
