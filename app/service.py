"""SoruPilot core: poll Trendyol questions, draft answers with AI, get the seller's approval on Telegram."""
from __future__ import annotations

import asyncio
import html
import logging
import time

import httpx

from . import assistant
from .assistant import Draft
from .crypto import Vault
from .store import Store
from .telegram import TelegramError
from .trendyol import MAX_ANSWER, MIN_ANSWER, TrendyolClient, TrendyolError

log = logging.getLogger("sorupilot")
NEW_PER_CYCLE = 10          # drafts per store per poll, so one busy store cannot starve the others
PRODUCT_TTL = 3600


class ServiceError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def _days_left(until: int, now: int) -> int:
    return max(0, -(-(until - now) // 86400))


class SoruPilot:
    def __init__(self, api, llm, settings, store: Store, vault: Vault, http: httpx.AsyncClient | None = None,
                 trendyol_factory=None):
        self.api, self.llm, self.settings, self.store, self.vault = api, llm, settings, store, vault
        self.http = http or httpx.AsyncClient(timeout=httpx.Timeout(30.0))
        self._factory = trendyol_factory or self._default_client
        self._products: dict[tuple[str, str], tuple[float, dict | None]] = {}
        self._playground: dict[tuple[int, str], int] = {}
        self._locks: dict[int, asyncio.Lock] = {}

    # ---------- Trendyol access ----------
    def _default_client(self, seller_id: str, api_key: str, api_secret: str) -> TrendyolClient:
        return TrendyolClient(seller_id, api_key, api_secret, integrator=self.settings.integrator_name,
                              base_url=self.settings.trendyol_base_url, client=self.http)

    def client_for(self, store: dict) -> TrendyolClient:
        if not store.get("seller_id") or not store.get("api_key_enc"):
            raise ServiceError("Önce Trendyol mağazanı bağla.")
        return self._factory(store["seller_id"], self.vault.open(store["api_key_enc"]),
                             self.vault.open(store["api_secret_enc"]))

    async def connect(self, owner_id: int, seller_id: str, api_key: str, api_secret: str) -> dict:
        seller_id, api_key, api_secret = seller_id.strip(), api_key.strip(), api_secret.strip()
        if not seller_id.isdigit() or not api_key or not api_secret:
            raise ServiceError("Satıcı ID (sadece rakam), API Key ve API Secret gerekli.")
        if self.store.seller_taken(seller_id, owner_id):
            raise ServiceError("Bu satıcı ID başka bir hesaba bağlı. Destek için bize yaz.", 409)
        client = self._factory(seller_id, api_key, api_secret)
        try:
            waiting = await client.check()
        except TrendyolError as exc:
            raise ServiceError(str(exc), 400) from None
        store, _ = self.store.ensure_store(owner_id)
        now = int(time.time())
        first_time = not store["seller_id"]
        fields = dict(seller_id=seller_id, api_key_enc=self.vault.seal(api_key),
                      api_secret_enc=self.vault.seal(api_secret), active=1, last_error="", expiry_notified=0)
        if not store["trial_until"]:
            fields["trial_until"] = now + self.settings.trial_days * 86400
        self.store.update_store(owner_id, **fields)
        if first_time:
            await self._tell_admins(f"🆕 Mağaza bağlandı: {store['owner_name'] or owner_id} "
                                    f"(id {owner_id}, satıcı {seller_id}), bekleyen soru: {waiting}")
        view = self.view(owner_id)
        view["waiting_now"] = waiting
        return view

    def disconnect(self, owner_id: int) -> dict:
        self.store.update_store(owner_id, seller_id="", api_key_enc="", api_secret_enc="", active=0, last_error="")
        return self.view(owner_id)

    def set_active(self, owner_id: int, active: bool) -> dict:
        store = self.store.store(owner_id)
        if active and not (store and store["seller_id"]):
            raise ServiceError("Önce Trendyol mağazanı bağla.")
        self.store.update_store(owner_id, active=int(active), last_error="" if active else store["last_error"])
        return self.view(owner_id)

    def view(self, owner_id: int) -> dict:
        store = self.store.store(owner_id)
        if not store:
            raise ServiceError("Hesap bulunamadı", 404)
        now = int(time.time())
        until = max(store["trial_until"], store["paid_until"])
        week = self.store.stats(owner_id, now - 7 * 86400)
        return {
            "owner_name": store["owner_name"], "store_name": store["store_name"],
            "connected": bool(store["seller_id"]), "seller_id": store["seller_id"],
            "active": bool(store["active"]), "chat_ready": bool(store["chat_ready"]),
            "mode": store["mode"], "rules": store["rules"], "tone": store["tone"], "signature": store["signature"],
            "plan": "paid" if store["paid_until"] > now else ("trial" if store["trial_until"] > now else
                                                               ("expired" if until else "none")),
            "days_left": _days_left(until, now), "price_text": self.settings.price_text,
            "payment_text": self.settings.payment_text,
            "last_poll": store["last_poll"], "last_error": store["last_error"],
            "week": {"answered": week.get("answered", 0) + week.get("auto_answered", 0),
                     "auto": week.get("auto_answered", 0), "pending": week.get("pending", 0),
                     "skipped": week.get("skipped", 0)},
        }

    # ---------- drafting ----------
    async def _product(self, client: TrendyolClient, product_main_id: str) -> dict | None:
        if not product_main_id:
            return None
        key = (client.seller_id, product_main_id)
        cached = self._products.get(key)
        if cached and time.time() - cached[0] < PRODUCT_TTL:
            return cached[1]
        try:
            product = await client.product(product_main_id)
        except TrendyolError as exc:
            log.warning("Ürün bilgisi alınamadı (%s): %s", client.seller_id, exc)
            return None
        self._products[key] = (time.time(), product)
        return product

    async def draft(self, store: dict, question: dict, product: dict | None) -> Draft:
        system = assistant.system_prompt(store, self.store.style_examples(store["owner_id"]))
        try:
            raw = await self.llm(system, [{"role": "user", "content": assistant.question_message(question, product)}])
        except Exception as exc:  # the model being down must never lose a question
            log.warning("AI taslak üretemedi: %s", exc)
            return Draft("", False, "Yapay zekâ şu an cevap üretemedi, elle yazman gerekiyor.")
        return assistant.parse(raw)

    async def playground(self, owner_id: int, question: str, product_main_id: str = "") -> dict:
        store = self.store.store(owner_id)
        day = time.strftime("%Y-%m-%d")
        used = self._playground.get((owner_id, day), 0)
        if used >= 30:
            raise ServiceError("Bugünlük deneme hakkın doldu (30). Yarın tekrar deneyebilirsin.", 429)
        self._playground[(owner_id, day)] = used + 1
        product = None
        if product_main_id and store["seller_id"]:
            product = await self._product(self.client_for(store), product_main_id.strip())
        result = await self.draft(store, {"text": question, "product_name": (product or {}).get("title", "")}, product)
        return {"answer": result.answer, "confident": result.confident, "note": result.note,
                "product_found": product is not None}

    # ---------- polling ----------
    async def poll_all(self) -> None:
        now = int(time.time())
        for store in self.store.expired(now):
            self.store.update_store(store["owner_id"], expiry_notified=1)
            await self._notify(store["owner_id"], self._expired_text())
        for store in self.store.pollable(now):
            if now - store["last_poll"] < self.settings.poll_interval:
                continue
            try:
                await self.poll_store(store["owner_id"])
            except Exception:
                log.exception("Mağaza taranamadı: %s", store["owner_id"])

    def _expired_text(self) -> str:
        text = (f"⏳ <b>{self.settings.product_name}</b> deneme süren doldu; yeni sorular artık taranmıyor.\n\n"
                f"Devam etmek için: {html.escape(self.settings.price_text)}")
        if self.settings.payment_text:
            text += "\n\n" + html.escape(self.settings.payment_text)
        return text

    async def poll_store(self, owner_id: int) -> int:
        lock = self._locks.setdefault(owner_id, asyncio.Lock())
        async with lock:
            store = self.store.store(owner_id)
            if not store or not store["seller_id"]:
                return 0
            client = self.client_for(store)
            self.store.update_store(owner_id, last_poll=int(time.time()))
            try:
                waiting = await client.waiting_questions()
            except TrendyolError as exc:
                await self._poll_failed(store, exc)
                return 0
            if store["last_error"]:
                self.store.update_store(owner_id, last_error="")
            known = self.store.known_ids(owner_id, [q["id"] for q in waiting])
            fresh = [q for q in waiting if q["id"] not in known and q["text"]][:NEW_PER_CYCLE]
            for question in fresh:
                await self._handle(store, client, question)
            return len(fresh)

    async def _poll_failed(self, store: dict, exc: TrendyolError) -> None:
        message = str(exc)
        if exc.auth_failed:
            # stop polling with rejected keys; the seller reconnects from the panel
            self.store.update_store(store["owner_id"], active=0, last_error=message)
            await self._notify(store["owner_id"], f"⚠️ {html.escape(message)}\n\nPanelden mağazanı yeniden bağla.",
                               panel_button=True)
        elif message != store["last_error"]:
            self.store.update_store(store["owner_id"], last_error=message)
        log.warning("Trendyol taraması başarısız (%s): %s", store["owner_id"], message)

    async def _handle(self, store: dict, client: TrendyolClient, question: dict) -> None:
        owner_id = store["owner_id"]
        product = await self._product(client, question["product_main_id"])
        draft = await self.draft(store, question, product)
        if store["mode"] == "auto" and draft.confident and draft.answer:
            self.store.add_question(owner_id, question, draft.answer, True, draft.note, "sending")
            try:
                await client.answer(question["id"], draft.answer)
            except TrendyolError as exc:
                self.store.update_question(owner_id, question["id"], status="pending",
                                           note=f"Otomatik gönderilemedi: {exc}"[:300])
            else:
                self.store.update_question(owner_id, question["id"], status="auto_answered",
                                           final_answer=draft.answer)
                await self._notify(owner_id, render(self.store.question(owner_id, question["id"]),
                                                    "🤖 Otomatik cevaplandı"))
                return
        else:
            self.store.add_question(owner_id, question, draft.answer, draft.confident, draft.note, "pending")
        await self._ask_approval(owner_id, question["id"])

    async def _ask_approval(self, owner_id: int, question_id: int) -> None:
        q = self.store.question(owner_id, question_id)
        buttons = [{"text": "✏️ Düzenle", "callback_data": f"ed:{question_id}"},
                   {"text": "⏭ Atla", "callback_data": f"sk:{question_id}"}]
        if q["draft"] and len(q["draft"]) >= MIN_ANSWER:
            buttons.insert(0, {"text": "✅ Gönder", "callback_data": f"ok:{question_id}"})
        message = await self._notify(owner_id, render(q), keyboard=[buttons])
        if message and isinstance(message, dict):
            self.store.update_question(owner_id, question_id, tg_message_id=message.get("message_id", 0))

    # ---------- answering ----------
    async def send_answer(self, owner_id: int, question_id: int, text: str | None = None) -> dict:
        """Publish the draft (or the seller's own text) on Trendyol. Used by Telegram buttons and the panel."""
        q = self.store.question(owner_id, question_id)
        if not q:
            raise ServiceError("Soru bulunamadı", 404)
        answer = (text if text is not None else q["draft"]).strip()
        if not MIN_ANSWER <= len(answer) <= MAX_ANSWER:
            raise ServiceError(f"Cevap {MIN_ANSWER}-{MAX_ANSWER} karakter olmalı (şu an {len(answer)}).")
        problems = assistant.policy_problems(answer)
        if problems:
            raise ServiceError("Trendyol bunu reddeder: cevapta " + ", ".join(problems) + " var. Çıkarıp tekrar yaz.")
        if not self.store.claim(owner_id, question_id, "sending"):
            raise ServiceError("Bu soru zaten işlenmiş.", 409)
        try:
            await self.client_for(self.store.store(owner_id)).answer(question_id, answer)
        except TrendyolError as exc:
            if exc.status in (400, 404, 409, 422):
                # usually: no longer waiting (answered in the seller panel or expired)
                self.store.update_question(owner_id, question_id, status="failed", error=str(exc)[:300])
            else:
                self.store.update_question(owner_id, question_id, status="pending")
            raise ServiceError(str(exc), 502) from None
        self.store.update_question(owner_id, question_id, status="answered", final_answer=answer)
        await self._refresh(owner_id, question_id, "✅ Gönderildi")
        return self.store.question(owner_id, question_id)

    async def skip(self, owner_id: int, question_id: int) -> dict:
        if not self.store.claim(owner_id, question_id, "skipped"):
            raise ServiceError("Bu soru zaten işlenmiş.", 409)
        await self._refresh(owner_id, question_id, "⏭ Atlandı (Trendyol panelinden cevaplayabilirsin)")
        return self.store.question(owner_id, question_id)

    async def _refresh(self, owner_id: int, question_id: int, status_line: str) -> None:
        q = self.store.question(owner_id, question_id)
        if not q or not q["tg_message_id"]:
            return
        try:
            await self.api("editMessageText", chat_id=owner_id, message_id=q["tg_message_id"],
                           text=render(q, status_line), parse_mode="HTML", disable_web_page_preview=True)
        except TelegramError:
            pass

    # ---------- Telegram ----------
    async def _notify(self, owner_id: int, text: str, keyboard: list | None = None, panel_button: bool = False):
        store = self.store.store(owner_id)
        if not store or not store["chat_ready"]:
            return None
        markup = None
        if keyboard:
            markup = {"inline_keyboard": keyboard}
        elif panel_button:
            markup = {"inline_keyboard": [[{"text": "Paneli aç", "web_app": {"url": self.settings.webapp_url + "/app"}}]]}
        try:
            return await self.api("sendMessage", chat_id=owner_id, text=text, parse_mode="HTML",
                                  disable_web_page_preview=True, **({"reply_markup": markup} if markup else {}))
        except TelegramError as exc:
            if exc.code == 403:  # the owner blocked the bot
                self.store.update_store(owner_id, chat_ready=0)
            log.warning("Telegram mesajı gönderilemedi (%s): %s", owner_id, exc.description)
            return None

    async def _tell_admins(self, text: str) -> None:
        for admin in self.settings.admin_ids:
            try:
                await self.api("sendMessage", chat_id=admin, text=text)
            except TelegramError:
                pass

    async def _reply(self, chat_id: int, text: str, **extra) -> None:
        try:
            await self.api("sendMessage", chat_id=chat_id, text=text, parse_mode="HTML",
                           disable_web_page_preview=True, **extra)
        except TelegramError as exc:
            log.warning("Yanıt gönderilemedi: %s", exc.description)

    def _panel_markup(self) -> dict:
        return {"inline_keyboard": [[{"text": "📋 Paneli aç", "web_app": {"url": self.settings.webapp_url + "/app"}}]]}

    async def on_update(self, update: dict) -> None:
        if "callback_query" in update:
            await self.on_callback(update["callback_query"])
        elif "message" in update:
            await self.on_message(update["message"])

    async def on_callback(self, cb: dict) -> None:
        owner_id = cb["from"]["id"]
        action, _, raw_id = (cb.get("data") or "").partition(":")
        notice = ""
        try:
            question_id = int(raw_id)
            if action == "ok":
                await self.send_answer(owner_id, question_id)
                notice = "Gönderildi ✅"
            elif action == "sk":
                await self.skip(owner_id, question_id)
                notice = "Atlandı"
            elif action == "ed":
                q = self.store.question(owner_id, question_id)
                if not q or q["status"] != "pending":
                    raise ServiceError("Bu soru zaten işlenmiş.")
                self.store.start_edit(owner_id, question_id)
                await self._reply(owner_id, f"✏️ Sorunun cevabını yaz ({MIN_ANSWER}-{MAX_ANSWER} karakter). "
                                            f"Vazgeçmek için /iptal\n\n<i>{html.escape(q['text'][:300])}</i>",
                                  reply_markup={"force_reply": True, "input_field_placeholder": "Cevabın..."})
        except ValueError:
            notice = "Geçersiz işlem"
        except ServiceError as exc:
            notice = str(exc)[:190]
        try:
            await self.api("answerCallbackQuery", callback_query_id=cb["id"], text=notice,
                           show_alert=len(notice) > 60)
        except TelegramError:
            pass

    async def on_message(self, message: dict) -> None:
        chat = message.get("chat") or {}
        user = message.get("from") or {}
        if chat.get("type") != "private" or not user.get("id") or user.get("is_bot"):
            return
        owner_id = user["id"]
        text = (message.get("text") or "").strip()
        name = " ".join(x for x in (user.get("first_name"), user.get("last_name")) if x)
        command = text.split()[0].split("@")[0].lower() if text.startswith("/") else ""

        if command == "/start":
            store, created = self.store.ensure_store(owner_id, name)
            self.store.update_store(owner_id, chat_ready=1)
            if created:
                await self._tell_admins(f"👋 Yeni kullanıcı: {name or owner_id} (id {owner_id})")
            await self._reply(owner_id, (
                f"Merhaba! Ben <b>{self.settings.product_name}</b>.\n\n"
                "Trendyol mağazana gelen müşteri sorularını birkaç dakikada fark ediyorum, ürün bilgilerine "
                "bakarak cevap taslağı yazıp buraya gönderiyorum. Sen tek tuşla onaylıyorsun, cevap Trendyol'da "
                "yayınlanıyor.\n\n"
                f"Başlamak için paneli aç ve mağazanı bağla. İlk {self.settings.trial_days} gün ücretsiz."),
                reply_markup=self._panel_markup())
            return
        if command in ("/uzat", "/liste") and owner_id in self.settings.admin_ids:
            await self._admin(owner_id, command, text.split()[1:])
            return
        store = self.store.store(owner_id)
        if not store:
            await self._reply(owner_id, "Başlamak için /start yaz.")
            return
        if command == "/iptal":
            self.store.pop_edit(owner_id)
            await self._reply(owner_id, "Tamam, vazgeçtim.")
            return
        if command == "/panel":
            await self._reply(owner_id, "Panel:", reply_markup=self._panel_markup())
            return
        if command == "/durum":
            v = self.view(owner_id)
            await self._reply(owner_id, (
                f"Mağaza: {'bağlı ✅' if v['connected'] else 'bağlı değil'} · "
                f"Tarama: {'açık' if v['active'] else 'kapalı'} · Mod: "
                f"{'otomatik' if v['mode'] == 'auto' else 'onaylı'}\n"
                f"Son 7 gün: {v['week']['answered']} cevap ({v['week']['auto']} otomatik), "
                f"{v['week']['pending']} bekleyen\nKalan gün: {v['days_left']}"
                + (f"\n⚠️ {html.escape(v['last_error'])}" if v["last_error"] else "")))
            return
        if command:
            await self._reply(owner_id, "Komutlar: /panel · /durum · /iptal")
            return
        if text and self.store.has_edit(owner_id):
            question_id = self.store.pop_edit(owner_id)
            if question_id is None:
                await self._reply(owner_id, "Düzenleme süresi doldu. Sorudaki ✏️ Düzenle'ye tekrar bas.")
                return
            try:
                await self.send_answer(owner_id, question_id, text)
            except ServiceError as exc:
                self.store.start_edit(owner_id, question_id)
                await self._reply(owner_id, f"⚠️ {html.escape(str(exc))}\nTekrar yaz ya da /iptal")
                return
            await self._reply(owner_id, "✅ Cevabın Trendyol'a gönderildi.")
            return
        await self._reply(owner_id, "Yeni sorular geldikçe buraya gönderiyorum. Ayarlar için /panel")

    async def _admin(self, admin_id: int, command: str, args: list[str]) -> None:
        now = int(time.time())
        if command == "/liste":
            lines = []
            for s in self.store.stores():
                until = max(s["trial_until"], s["paid_until"])
                state = "ödendi" if s["paid_until"] > now else ("deneme" if s["trial_until"] > now else "bitti")
                lines.append(f"{s['owner_id']} · {s['owner_name'] or '-'} · satıcı {s['seller_id'] or '-'} · "
                             f"{state} ({_days_left(until, now)}g) · {'açık' if s['active'] else 'kapalı'}")
            await self._reply(admin_id, html.escape("\n".join(lines) or "Henüz mağaza yok."))
            return
        try:
            target, days = int(args[0]), int(args[1])
        except (IndexError, ValueError):
            await self._reply(admin_id, "Kullanım: /uzat &lt;kullanıcı_id&gt; &lt;gün&gt;")
            return
        store = self.store.store(target)
        if not store:
            await self._reply(admin_id, "Bu id ile mağaza yok.")
            return
        paid_until = max(now, store["paid_until"]) + days * 86400
        self.store.update_store(target, paid_until=paid_until, expiry_notified=0,
                                active=1 if store["seller_id"] else store["active"])
        await self._reply(admin_id, f"Tamam: {target} → {time.strftime('%d.%m.%Y', time.localtime(paid_until))}")
        await self._notify(target, f"✅ Aboneliğin {days} gün uzatıldı. Teşekkürler!")

    async def close(self) -> None:
        await self.http.aclose()


def render(q: dict, status_line: str = "") -> str:
    """Telegram message for one question (HTML)."""
    product = html.escape(q["product_name"][:120] or "Ürün")
    if q["web_url"]:
        product = f'<a href="{html.escape(q["web_url"], quote=True)}">{product}</a>'
    parts = [f"❓ <b>Yeni soru</b> · {product}", f"<blockquote>{html.escape(q['text'][:1000])}</blockquote>"]
    answer = q["final_answer"] or q["draft"]
    if answer:
        parts.append(f"💬 <b>{'Cevap' if q['final_answer'] else 'Taslak'}:</b>\n{html.escape(answer)}")
    if q["note"] and not q["final_answer"]:
        parts.append(f"⚠️ <i>{html.escape(q['note'])}</i>")
    if status_line:
        parts.append(f"<b>{html.escape(status_line)}</b>")
    return "\n\n".join(parts)
