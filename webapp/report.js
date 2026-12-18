/* Free Q&A report widget: Telegram login -> Trendyol API connect -> read-only report.
   Mounts into every element with [data-free-report]. Shares the panel's session (localStorage). */
(() => {
  "use strict";
  const mounts = document.querySelectorAll("[data-free-report]");
  if (!mounts.length) return;

  const TOKEN_KEY = "sorupilot.session";
  const store = {
    get() { try { return localStorage.getItem(TOKEN_KEY) || ""; } catch (_) { return ""; } },
    set(v) { try { localStorage.setItem(TOKEN_KEY, v); } catch (_) { /* this page only */ } },
    clear() { try { localStorage.removeItem(TOKEN_KEY); } catch (_) { /* ignore */ } },
  };
  let session = store.get();
  let pub = {};
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const num = (n) => (n === null || n === undefined) ? "—" : Number(n).toLocaleString("tr-TR");

  const css = document.createElement("style");
  css.textContent = `
  .fr{background:var(--card);border:1px solid var(--line);border-radius:18px;padding:clamp(20px,3vw,32px);box-shadow:0 30px 60px -40px rgba(11,93,99,.45)}
  .fr h3{margin-bottom:6px}.fr .sub{color:var(--mute);font-size:15px;margin-bottom:20px}
  .fr-steps{display:flex;gap:8px;margin-bottom:22px;flex-wrap:wrap}
  .fr-steps span{font-size:13px;font-weight:600;padding:5px 12px;border-radius:999px;background:var(--alt);color:var(--mute)}
  .fr-steps span.on{background:var(--teal);color:#fff}.fr-steps span.done{color:var(--ok)}
  .fr label{display:block;font-size:14px;font-weight:600;margin:14px 0 6px}
  .fr input[type=text],.fr input[type=password]{width:100%;min-height:46px;padding:0 14px;border-radius:10px;border:1.5px solid var(--line);background:var(--bg);color:var(--ink);font:16px Inter,sans-serif}
  .fr input:focus{border-color:var(--teal);outline:none}
  .fr .chk{display:flex;gap:10px;align-items:flex-start;font-weight:400;font-size:14px;color:var(--mute);margin-top:16px}
  .fr .chk input{margin-top:3px;flex:none}
  .fr .btn{margin-top:18px;width:100%;justify-content:center}
  .fr .btn[disabled]{opacity:.6;cursor:wait}
  .fr .err{color:#c0392b;font-size:14px;margin-top:12px;min-height:1em}
  .fr .help{margin-top:14px;font-size:14px}.fr .help summary{font-size:14px;color:var(--teal);font-weight:600}
  .fr .help ol{margin:10px 0 0;padding-left:20px;color:var(--mute);display:block}.fr .help li{display:list-item}.fr .help li::before{content:none}
  .fr .safe{display:flex;gap:8px;align-items:flex-start;font-size:13px;color:var(--mute);margin-top:14px}
  .fr .widget{min-height:48px;margin:6px 0 4px}
  .fr-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;margin:18px 0}
  .fr-grid div{background:var(--alt);border-radius:12px;padding:14px}
  .fr-grid b{display:block;font:700 26px Inter,sans-serif}.fr-grid span{font-size:13px;color:var(--mute)}
  .fr-bars{display:grid;gap:8px;margin:10px 0 20px}
  .fr-bar{display:grid;grid-template-columns:150px minmax(0,1fr) 36px;gap:10px;align-items:center;font-size:14px}
  .fr-bar i{display:block;height:10px;border-radius:6px;background:var(--teal)}
  .fr-sample{border:1px solid var(--line);border-radius:12px;padding:14px;margin-top:10px;font-size:15px}
  .fr-sample .q{border-left:3px solid var(--hot);padding-left:10px;margin-bottom:10px}
  .fr-sample .a{background:var(--alt);border-radius:10px;padding:10px 12px}
  .fr-sample small{display:block;color:var(--mute);font-size:12.5px;margin-bottom:4px}
  .fr h4{font:600 16px Inter,sans-serif;margin:22px 0 6px}
  .fr .cta2{display:flex;gap:10px;flex-wrap:wrap;margin-top:20px}.fr .cta2 .btn{width:auto;margin-top:0}
  .fr-prod{display:grid;gap:6px;margin-top:6px}.fr-prod div{display:flex;justify-content:space-between;gap:12px;font-size:15px;padding:8px 12px;border-radius:10px;background:var(--alt)}
  @media(max-width:520px){.fr-bar{grid-template-columns:110px minmax(0,1fr) 30px}}`;
  document.head.appendChild(css);

  async function call(path, options = {}) {
    const res = await fetch(path, { ...options, headers: { "Content-Type": "application/json",
      ...(session ? { Authorization: `Bearer ${session}` } : {}) } });
    const body = await res.json().catch(() => ({}));
    if (res.status === 401 && path !== "/api/auth/telegram") { session = ""; store.clear(); }
    if (!res.ok) throw Object.assign(new Error((Array.isArray(body.detail) ? "Girilen değerleri kontrol et." : body.detail)
      || "Bir şeyler ters gitti. Tekrar dene."), { status: res.status });
    return body;
  }

  const steps = (n) => `<div class="fr-steps">${["1 · Telegram ile giriş", "2 · Mağazayı bağla", "3 · Rapor"]
    .map((t, i) => `<span class="${i + 1 === n ? "on" : i + 1 < n ? "done" : ""}">${i + 1 < n ? "✓ " : ""}${t}</span>`).join("")}</div>`;

  const HELP = `<details class="help"><summary>Bu bilgileri nerede bulurum?</summary><ol>
    <li>Trendyol satıcı paneline mağazanın ana kullanıcısıyla gir.</li>
    <li>Sağ üstte mağaza adına tıkla → <b>Hesap Bilgilerim</b>.</li>
    <li><b>Entegrasyon Bilgileri</b> sekmesinde Satıcı ID, API Key ve API Secret yazar. Kopyalayıp buraya yapıştır.</li>
  </ol><p class="mute" style="margin-top:8px;font-size:13px">Bu sayfayı sadece panelin ana kullanıcısı görür. Görmüyorsan mağaza sahibinden iste.</p></details>`;

  const SAFE = `<p class="safe">🔒 <span>Rapor için sadece okuma yapılır, Trendyol'a hiçbir cevap gönderilmez. Anahtarlar şifreli saklanır; panelden "Bağlantıyı kaldır" dediğin an silinir.</span></p>`;

  function renderLogin(box, message) {
    box.innerHTML = `${steps(1)}<h3>Ücretsiz soru-cevap raporun</h3>
      <p class="sub">Önce Telegram ile giriş yap. Rapor ve taslaklar sana buradan ulaşır; şifre oluşturman gerekmez.</p>
      <div class="widget"></div><p class="err">${esc(message || "")}</p>${SAFE}`;
    const widget = box.querySelector(".widget");
    if (!pub.bot_username) {
      widget.innerHTML = `<a class="btn" href="https://t.me/SiyahKare">Raporu Telegram'dan iste</a>`;
      return;
    }
    const s = document.createElement("script");
    s.async = true; s.src = "https://telegram.org/js/telegram-widget.js?22";
    s.dataset.telegramLogin = pub.bot_username; s.dataset.size = "large";
    s.dataset.onauth = "onSoruPilotReportAuth(user)";
    widget.appendChild(s);
  }

  function renderConnect(box, me, message) {
    if (me && me.connected) {
      box.innerHTML = `${steps(2)}<h3>Mağazan bağlı</h3>
        <p class="sub">${esc(me.store_name || "Trendyol mağazan")} için son 28 günün raporunu hazırlayalım.</p>
        <button class="btn" type="button">Raporumu oluştur</button><p class="err">${esc(message || "")}</p>${SAFE}`;
      box.querySelector("button").onclick = (e) => run(box, e.currentTarget, null);
      return;
    }
    const days = pub.trial_days || 7;
    box.innerHTML = `${steps(2)}<h3>Trendyol mağazanı bağla</h3>
      <p class="sub">Satıcı panelindeki entegrasyon bilgilerini gir. Yaklaşık 1 dakika sürer.</p>
      <form novalidate>
        <label for="fr-sid">Satıcı ID</label><input id="fr-sid" type="text" inputmode="numeric" autocomplete="off" required placeholder="Örn. 123456">
        <label for="fr-key">API Key</label><input id="fr-key" type="text" autocomplete="off" required>
        <label for="fr-sec">API Secret</label><input id="fr-sec" type="password" autocomplete="off" required>
        ${HELP}
        <label class="chk"><input type="checkbox" required> <span><a href="/gizlilik" target="_blank">Gizlilik ve KVKK metnini</a> okudum. Bilgilerimin rapor ve ${days} günlük ücretsiz deneme için şifreli saklanmasını kabul ediyorum. Deneme onaylı modda başlar; ben onaylamadan hiçbir cevap yayınlanmaz.</span></label>
        <button class="btn" type="submit">Ücretsiz raporumu oluştur</button>
        <p class="err">${esc(message || "")}</p>
      </form>${SAFE}`;
    const form = box.querySelector("form");
    form.onsubmit = (e) => {
      e.preventDefault();
      const err = form.querySelector(".err");
      const sid = form.querySelector("#fr-sid").value.trim(), key = form.querySelector("#fr-key").value.trim(),
        sec = form.querySelector("#fr-sec").value.trim();
      if (!/^\d+$/.test(sid)) { err.textContent = "Satıcı ID sadece rakamlardan oluşur."; return; }
      if (!key || !sec) { err.textContent = "API Key ve API Secret gerekli."; return; }
      if (!form.querySelector(".chk input").checked) { err.textContent = "Devam etmek için onay kutusunu işaretle."; return; }
      run(box, form.querySelector("button"), { seller_id: sid, api_key: key, api_secret: sec });
    };
  }

  async function run(box, button, creds) {
    const err = box.querySelector(".err");
    button.disabled = true; err.textContent = "";
    const label = button.textContent;
    try {
      if (creds) { button.textContent = "Trendyol bağlantısı kontrol ediliyor…"; await call("/api/connect", { method: "POST", body: JSON.stringify(creds) }); }
      button.textContent = "Son 28 günün soruları okunuyor…";
      const report = await call("/api/report", { method: "POST" });
      renderReport(box, report);
    } catch (e) {
      if (e.status === 401) { renderLogin(box, e.message); return; }
      err.textContent = e.message; button.disabled = false; button.textContent = label;
    }
  }

  function renderReport(box, r) {
    const resp = r.response || {};
    const max = Math.max(1, ...(r.topics || []).map((t) => t.count));
    const bot = pub.bot_username ? `https://t.me/${pub.bot_username}?start=rapor` : "https://t.me/SiyahKare";
    const empty = !r.total;
    box.innerHTML = `${steps(3)}<h3>Son ${r.days} günün soru-cevap raporu</h3>
      <p class="sub">Tüm sayılar mağazanın kendi Trendyol sorularından hesaplandı. Özet Telegram'ına da gönderildi.</p>
      ${empty ? `<p>Bu dönemde mağazana soru gelmemiş. Yeni sorular geldikçe SoruPilot onları yakalar ve taslağı Telegram'ına yollar.</p>` : `
      <div class="fr-grid">
        <div><b>${num(r.total)}</b><span>toplam soru (günde ~${num(r.per_day)})</span></div>
        <div><b>${resp.median_hours === null ? "—" : num(resp.median_hours) + " sa"}</b><span>ortanca cevap süresi</span></div>
        <div><b>%${num(resp.over_24h_pct)}</b><span>24 saatten geç cevaplanan</span></div>
        <div><b>${num(r.waiting)}</b><span>şu an cevap bekleyen${r.waiting_oldest_hours ? ` (en eskisi ${num(r.waiting_oldest_hours)} sa)` : ""}</span></div>
      </div>
      <p class="mute" style="font-size:14px">Soruların %${num(r.off_hours_pct)}'i akşam 20:00 sonrası, sabah 08:00 öncesi ya da hafta sonu geldi. 1 saat içinde cevaplananların oranı: %${num(resp.within_1h_pct)}.</p>
      <h4>En sık sorulan konular</h4>
      <div class="fr-bars">${(r.topics || []).map((t) => `<div class="fr-bar"><span>${esc(t.name)}</span><i style="width:${Math.max(4, t.count / max * 100)}%"></i><span>${num(t.count)}</span></div>`).join("")}</div>
      <h4>En çok soru alan ürünler</h4>
      <div class="fr-prod">${(r.top_products || []).map((p) => `<div><span>${esc(p.name)}</span><span class="mute">${num(p.count)} soru</span></div>`).join("")}</div>`}
      ${(r.samples || []).length ? `<h4>SoruPilot bu sorulara ne yazardı?</h4>
      <p class="mute" style="font-size:14px">Ürün bilgin kullanılarak yazıldı. Hiçbiri Trendyol'a gönderilmedi.</p>
      ${r.samples.map((s) => `<div class="fr-sample">
        <div class="q"><small>${esc(s.product_name || "Ürün")} · ${s.status === "WAITING_FOR_ANSWER" ? `${num(s.waited_hours)} saattir cevap bekliyor` : `${num(s.waited_hours)} saatte cevaplanmış`}</small>${esc(s.question)}</div>
        <div class="a"><small>💬 SoruPilot taslağı${s.needs_seller ? " · senin onayın gerekir" : ""}</small>${esc(s.draft || "Bu soru için ürün bilgisi yetmedi; SoruPilot bunu sana sorardı.")}
        ${s.note ? `<small style="margin-top:6px">⚠️ ${esc(s.note)}</small>` : ""}</div></div>`).join("")}` : ""}
      <h4>Şimdi ne olacak?</h4>
      <p class="mute" style="font-size:15px">${pub.trial_days || 7} günlük ücretsiz denemen başladı. Yeni soruların taslakları Telegram'ına gelsin diye botla sohbeti başlat; sen onaylamadan hiçbir cevap yayınlanmaz. İstemezsen panelden tek tıkla kapatırsın.</p>
      <div class="cta2"><a class="btn" href="${esc(bot)}">Telegram'da botu başlat</a><a class="btn line" href="/app">Paneli aç</a></div>`;
    box.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  async function mount(box) {
    if (!session) { renderLogin(box); return; }
    try { renderConnect(box, await call("/api/me")); }
    catch (e) { renderLogin(box, e.status === 401 ? "" : e.message); }
  }

  window.onSoruPilotReportAuth = async (user) => {
    try {
      const res = await call("/api/auth/telegram", { method: "POST", body: JSON.stringify(user) });
      session = res.token; store.set(session);
      mounts.forEach(mount);
    } catch (e) { mounts.forEach((b) => renderLogin(b, e.message)); }
  };

  fetch("/api/public").then((r) => r.ok ? r.json() : {}).catch(() => ({})).then((p) => { pub = p || {}; mounts.forEach(mount); });
})();
