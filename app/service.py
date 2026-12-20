"""SoruPilot core: poll Trendyol questions, draft answers with AI, get the seller's approval on Telegram."""
from __future__ import annotations

import asyncio
import html
import logging
import time

import httpx

from . import assistant, report as qa_report
from .assistant import Draft
from .crypto import Vault
from .store import Store
from .telegram import TelegramError
from .trendyol import MAX_ANSWER, MIN_ANSWER, TrendyolClient, TrendyolError

log = logging.getLogger("sorupilot")
PUBLICATION_CHECKS_PER_CYCLE = 5
NEW_PER_CYCLE = 10          # drafts per store per poll, so one busy store cannot starve the others
PRODUCT_TTL = 3600
MONTH = 30 * 24 * 60 * 60   # the only subscription period Telegram allows
RETENTION = 365 * 86400     # question history kept at most 12 months (see /gizlilik)
RENEWAL_GRACE = 86400       # a subscription this close to its end is left alone, so its renewal is never blocked
REPORT_DAYS = 28            # free report period: two 14-day windows
REPORT_WINDOW = 14 * 86400 * 1000
REPORT_MAX_PAGES = 20       # per window, 50 questions a page
REPORT_CACHE = 15 * 60      # a store gets a fresh report at most every 15 minutes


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
        self._reports: dict[int, tuple[float, dict]] = {}
        self._locks: dict[int, asyncio.Lock] = {}
        self._pruned = 0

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
            stage_id = self.stage_question_id
            if stage_id is None:
                waiting = await client.check()
            else:
                question = await client.question_by_id(stage_id)
                waiting = int(question["status"] == "WAITING_FOR_ANSWER")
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

    @property
    def approval_required(self) -> bool:
        return self.settings.trendyol_environment == "stage"

    @property
    def stage_question_id(self) -> int | None:
        return self.settings.trendyol_stage_question_id if self.approval_required else None

    def check_question_scope(self, question_id: int) -> None:
        if self.approval_required and question_id != self.stage_question_id:
            raise ServiceError("Bu soru, test pilotu için seçilmedi.", 404)

    def update_settings(self, owner_id: int, values: dict) -> dict:
        if self.approval_required and values.get("mode") == "auto":
            raise ServiceError("Trendyol test ortamında her cevap için satıcı onayı gerekir.")
        self.store.update_settings(owner_id, values)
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
            "mode": "approve" if self.approval_required else store["mode"],
            "approval_required": self.approval_required,
            "stage_question_id": self.stage_question_id,
            "rules": store["rules"], "tone": store["tone"], "signature": store["signature"],
            "plan": "paid" if store["paid_until"] > now else ("trial" if store["trial_until"] > now else
                                                               ("expired" if until else "none")),
            "days_left": _days_left(until, now), "price_text": self.settings.price_text,
            "payment_text": self.settings.payment_text, "stars_price": self.settings.stars_price,
            "support_username": self.settings.support_username,
            "last_poll": store["last_poll"], "last_error": store["last_error"],
            "steps": {"chat": bool(store["chat_ready"]), "connect": bool(store["seller_id"]),
                      "rules": len(store["rules"].strip()) >= 20, "try": bool(store["tried"]),
                      "live": bool(store["active"] and store["seller_id"])},
            "payments": [{"amount": p["amount"], "currency": p["currency"], "recurring": bool(p["recurring"]),
                          "paid_until": p["paid_until"], "refunded": bool(p["refunded"]),
                          "created_at": p["created_at"]} for p in self.store.payments(owner_id, 6)],
            "week": {"answered": week.get("answered", 0) + week.get("auto_answered", 0),
                      "auto": week.get("auto_answered", 0), "pending": week.get("pending", 0),
                     "submitted": week.get("submitted", 0) + week.get("submitted_auto", 0),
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
        examples = [] if self.approval_required else self.store.style_examples(store["owner_id"])
        system = assistant.system_prompt(store, examples)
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
        if not store["tried"]:
            self.store.update_store(owner_id, tried=1)
        product = None
        if product_main_id and store["seller_id"]:
            product = await self._product(self.client_for(store), product_main_id.strip())
        result = await self.draft(store, {"text": question, "product_name": (product or {}).get("title", "")}, product)
        return {"answer": result.answer, "confident": result.confident, "note": result.note,
                "product_found": product is not None}

    # ---------- free Q&A report ----------
    async def report(self, owner_id: int) -> dict:
        """Read-only report of the store's last REPORT_DAYS days of questions, plus a few example drafts.

        Never answers anything on Trendyol. Draws on the same encrypted credentials as the trial.
        """
        if self.approval_required:
            raise ServiceError("Ortak test mağazasında mağaza geneli rapor kapalıdır.", 403)
        cached = self._reports.get(owner_id)
        if cached and time.time() - cached[0] < REPORT_CACHE:
            return cached[1]
        store = self.store.store(owner_id)
        if not store or not store["seller_id"]:
            raise ServiceError("Önce Trendyol mağazanı bağla.")
        client = self.client_for(store)
        now_ms = int(time.time() * 1000)
        start_ms = now_ms - REPORT_DAYS * 86400 * 1000
        questions: list[dict] = []
        try:
            window_start = start_ms
            while window_start < now_ms:
                window_end = min(window_start + REPORT_WINDOW, now_ms)
                page, pages = 0, 1
                while page < min(pages, REPORT_MAX_PAGES):
                    batch, pages = await client.questions_between(window_start, window_end, page=page, size=50)
                    questions.extend(batch)
                    if not batch:
                        break
                    page += 1
                window_start = window_end + 1
        except TrendyolError as exc:
            raise ServiceError(str(exc), 429 if exc.status == 429 else 400) from None

        result = qa_report.build(questions, now_ms, REPORT_DAYS)
        samples = []
        for q in qa_report.pick_samples(questions, limit=3):
            product = await self._product(client, q.get("product_main_id", ""))
            draft = await self.draft(store, q, product)
            samples.append({"question": q["text"], "product_name": q.get("product_name", ""),
                            "web_url": q.get("web_url", ""), "status": q.get("status", ""),
                            "waited_hours": round(((q.get("answered_at") or now_ms) - (q.get("created_at") or now_ms))
                                                  / 3_600_000, 1),
                            "store_answer": q.get("answer", ""),
                            "draft": draft.answer, "needs_seller": not draft.confident, "note": draft.note})
        result["samples"] = samples
        result["generated_at"] = now_ms // 1000
        self._reports[owner_id] = (time.time(), result)

        await self._notify(owner_id, html.escape(qa_report.telegram_summary(result)), panel_button=True)
        await self._tell_admins(f"📊 Ücretsiz rapor: {html.escape(store['owner_name'] or str(owner_id))} (satıcı {store['seller_id']}) · "
                                f"{result['total']} soru, bekleyen {result['waiting']}")
        return result

    # ---------- polling ----------
    async def poll_all(self) -> None:
        now = int(time.time())
        if now - self._pruned > 86400:
            self._pruned = now
            removed = self.store.prune(now - RETENTION)
            if removed:
                log.info("%s eski soru silindi", removed)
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
        text = (f"⏳ <b>{self.settings.product_name}</b> süren doldu; yeni sorular artık taranmıyor.\n\n"
                f"Devam etmek için: {html.escape(self.settings.price_text)}")
        if self.settings.stars_price:
            text += f"\n\n⭐ Telegram Yıldızları ile aylık abonelik: {self.settings.stars_price} ⭐ — /abonelik"
        if self.settings.payment_text:
            text += "\n\n" + html.escape(self.settings.payment_text)
        return text

    # ---------- payments (Telegram Stars subscription) ----------
    async def invoice_link(self, owner_id: int) -> str:
        if not self.settings.stars_price:
            raise ServiceError("Yıldız ile ödeme şu an kapalı.", 404)
        if not self.store.store(owner_id):
            raise ServiceError("Hesap bulunamadı", 404)
        if self.store.active_subscription(owner_id, int(time.time())):
            raise ServiceError(self._already_subscribed_text(), 409)
        return await self.api(
            "createInvoiceLink", title=f"{self.settings.product_name} aylık"[:32],
            description=(f"{self.settings.product_name}: Trendyol sorularına AI cevap taslağı, Telegram'dan onay. "
                         "Her ay otomatik yenilenir, Telegram ayarlarından iptal edebilirsin.")[:255],
            payload=f"sub:{owner_id}", currency="XTR",
            prices=[{"label": "Aylık abonelik", "amount": self.settings.stars_price}],
            subscription_period=MONTH)

    def _already_subscribed_text(self) -> str:
        return ("Zaten aktif bir aboneliğin var, ikinci kez ücret alınmasın diye yenisini açmıyoruz. "
                "Yönetmek ya da iptal ettiysen yeniden açmak için: Telegram → Ayarlar → Yıldızlarım → Abonelikler.")

    def _blocks_new_subscription(self, owner_id: int, now: int) -> bool:
        """True if a paid subscription already runs well past now (Telegram would charge both every month)."""
        current = self.store.active_subscription(owner_id, now)
        return bool(current and current["paid_until"] > now + RENEWAL_GRACE)

    async def on_pre_checkout(self, query: dict) -> None:
        """Telegram asks before charging; we must answer within 10 seconds."""
        error = ""
        owner_id = query["from"]["id"]
        payload = query.get("invoice_payload", "")
        if payload != f"sub:{owner_id}":
            error = "Bu ödeme bağlantısı sana ait değil. Panelden yeniden dene."
        elif query.get("currency") != "XTR" or query.get("total_amount") != self.settings.stars_price:
            error = "Fiyat güncellendi. Panelden yeni ödeme bağlantısı al."
        elif not self.store.store(owner_id):
            error = "Önce botta /start yaz."
        elif self._blocks_new_subscription(owner_id, int(time.time())):
            # an old invoice link or a second /abonelik must not start a parallel subscription
            error = self._already_subscribed_text()[:255]
        try:
            await self.api("answerPreCheckoutQuery", pre_checkout_query_id=query["id"], ok=not error,
                           **({"error_message": error} if error else {}))
        except TelegramError as exc:
            log.warning("Ödeme onayı gönderilemedi: %s", exc.description)

    async def on_payment(self, owner_id: int, payment: dict) -> None:
        charge_id = payment.get("telegram_payment_charge_id", "")
        if not charge_id or payment.get("invoice_payload") != f"sub:{owner_id}":
            log.warning("Tanınmayan ödeme: %s", payment.get("invoice_payload"))
            return
        store = self.store.store(owner_id)
        now = int(time.time())
        # renewals carry the new end date; fall back to one month on top of what is left
        until = int(payment.get("subscription_expiration_date") or 0) or max(now, store["paid_until"]) + MONTH
        renewal = payment.get("is_recurring") and not payment.get("is_first_recurring")
        earlier = None if renewal else self.store.active_subscription(owner_id, now)
        if not self.store.add_payment(charge_id, owner_id, int(payment.get("total_amount", 0)),
                                      payment.get("currency", ""), bool(payment.get("is_recurring")), until):
            return  # already handled
        # `active` is left as the seller set it: a paused store stays paused after a payment, and an
        # expired store resumes on its own because polling only checks the trial/paid dates
        self.store.update_store(owner_id, paid_until=max(until, store["paid_until"]), expiry_notified=0)
        if earlier and earlier["charge_id"] != charge_id:
            # pre-checkout normally stops this; it can still slip through near the end of a period
            await self._tell_admins(f"⚠️ Çift abonelik: {store['owner_name'] or owner_id} (id {owner_id}) "
                                    f"zaten abone (charge {earlier['charge_id']}) ama yeni bir abonelik başlattı "
                                    f"(charge {charge_id}). İade için: /iade {owner_id} {charge_id}")
        await self._notify(owner_id, ("🔁 Aboneliğin yenilendi" if renewal else "✅ Aboneliğin başladı, teşekkürler!")
                           + f"\nBir sonraki yenileme: {time.strftime('%d.%m.%Y', time.localtime(until))}")
        await self._tell_admins(f"💰 {'Yenileme' if renewal else 'Yeni abone'}: "
                                f"{store['owner_name'] or owner_id} (id {owner_id}) · "
                                f"{payment.get('total_amount')} {payment.get('currency')} · charge {charge_id}")

    async def poll_store(self, owner_id: int) -> int:
        lock = self._locks.setdefault(owner_id, asyncio.Lock())
        async with lock:
            store = self.store.store(owner_id)
            if not store or not store["seller_id"]:
                return 0
            client = self.client_for(store)
            self.store.update_store(owner_id, last_poll=int(time.time()))
            try:
                stage_id = self.stage_question_id
                if stage_id is None:
                    waiting = await client.waiting_questions()
                elif self.store.question(owner_id, stage_id):
                    waiting = []
                else:
                    question = await client.question_by_id(stage_id)
                    waiting = [question] if question["status"] == "WAITING_FOR_ANSWER" else []
            except TrendyolError as exc:
                await self._poll_failed(store, exc)
                return 0
            if store["last_error"]:
                self.store.update_store(owner_id, last_error="")
            known = self.store.known_ids(owner_id, [q["id"] for q in waiting])
            fresh = [q for q in waiting if q["id"] not in known and q["text"]][:NEW_PER_CYCLE]
            if not await self._reconcile_publications(store, client):
                return 0
            for question in fresh:
                await self._handle(store, client, question)
            return len(fresh)

    async def _reconcile_publications(self, store: dict, client: TrendyolClient) -> bool:
        owner_id, seller_id = store["owner_id"], store["seller_id"]
        for q in self.store.submitted_questions(owner_id, seller_id, PUBLICATION_CHECKS_PER_CYCLE,
                                                question_id=self.stage_question_id):
            fields = {"publication_checked_at": time.time_ns()}
            try:
                remote, active_id, rejected_id = await client.question_status(q["id"])
            except TrendyolError as exc:
                self.store.reconcile_submission(q, **fields)
                if exc.auth_failed:
                    await self._poll_failed(store, exc)
                    return False
                if exc.status == 429:
                    return False
                continue

            sent_id = q["trendyol_answer_id"]
            notice = ""
            if remote == "ANSWERED":
                if sent_id and active_id == sent_id:
                    fields["status"] = "auto_answered" if q["status"] == "submitted_auto" else "answered"
                    notice = "✅ Trendyol’da yayınlandı"
                elif not sent_id or active_id:
                    fields.update(status="unverified",
                                  error="Trendyol’da cevap var, ancak gönderdiğimiz yanıt doğrulanamadı.")
                    notice = "⚠️ Yayın teyidi yok. Trendyol panelini kontrol et."
            elif remote == "WAITING_FOR_ANSWER" and sent_id and rejected_id == sent_id:
                fields.update(status="pending", draft=q["final_answer"], final_answer="",
                              note="Trendyol yanıtı reddetti. Düzenleyip yeniden gönderebilirsin.", error="")
            elif remote in {"REJECTED", "UNANSWERED"}:
                fields.update(status="unverified",
                              error="Trendyol’da soru kapalı. Yanıt yeniden gönderilmedi.")
                notice = "⚠️ Trendyol’da soru kapalı. Yanıt yeniden gönderilmedi."

            if self.store.reconcile_submission(q, **fields):
                if notice:
                    await self._refresh(owner_id, q["id"], notice)
                elif fields.get("status") == "pending":
                    await self._ask_approval(owner_id, q["id"])
        return True

    async def _record_submission(self, store: dict, question_id: int, answer: str, answer_id: str,
                                 automatic: bool = False) -> None:
        owner_id = store["owner_id"]
        self.store.update_question(owner_id, question_id, status="submitted_auto" if automatic else "submitted",
                                   final_answer=answer, trendyol_answer_id=answer_id or "",
                                   submission_seller_id=store["seller_id"], publication_checked_at=0,
                                   note="", error="")
        notice = "📨 Trendyol’a gönderildi · Yayın onayı bekleniyor"
        if automatic:
            message = await self._notify(owner_id, render(self.store.question(owner_id, question_id), notice))
            if isinstance(message, dict):
                self.store.update_question(owner_id, question_id, tg_message_id=message.get("message_id", 0))
        else:
            await self._refresh(owner_id, question_id, notice)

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
        if not self.approval_required and store["mode"] == "auto" and draft.confident and draft.answer:
            self.store.add_question(owner_id, question, draft.answer, True, draft.note, "sending")
            try:
                answer_id = await client.answer(question["id"], draft.answer)
            except TrendyolError as exc:
                self.store.update_question(owner_id, question["id"], status="pending",
                                           note=f"Otomatik gönderilemedi: {exc}"[:300])
            else:
                await self._record_submission(store, question["id"], draft.answer, answer_id, automatic=True)
                return
        else:
            self.store.add_question(owner_id, question, draft.answer, draft.confident, draft.note, "pending")
        await self._ask_approval(owner_id, question["id"])

    async def _ask_approval(self, owner_id: int, question_id: int) -> None:
        q = self.store.question(owner_id, question_id)
        buttons = [{"text": "✏️ Düzenle", "callback_data": f"ed:{question_id}"},
                   {"text": "⏭ Atla", "callback_data": f"sk:{question_id}"}]
        if q["draft"] and not q["trendyol_answer_id"] and len(q["draft"]) >= MIN_ANSWER:
            buttons.insert(0, {"text": "✅ Gönder", "callback_data": f"ok:{question_id}"})
        rejected = bool(q["trendyol_answer_id"])
        notice = "⚠️ Trendyol reddetti · Düzenle ve yeniden gönder" if rejected else ""
        if rejected and await self._refresh(owner_id, question_id, notice, keyboard=[buttons]):
            return
        message = await self._notify(owner_id, render(q, notice), keyboard=[buttons])
        if message and isinstance(message, dict):
            self.store.update_question(owner_id, question_id, tg_message_id=message.get("message_id", 0))

    # ---------- answering ----------
    async def send_answer(self, owner_id: int, question_id: int, text: str | None = None) -> dict:
        """Submit a reply from Telegram or the panel; a later poll confirms publication."""
        self.check_question_scope(question_id)
        q = self.store.question(owner_id, question_id)
        if not q:
            raise ServiceError("Soru bulunamadı", 404)
        answer = (text if text is not None else q["draft"]).strip()
        if not MIN_ANSWER <= len(answer) <= MAX_ANSWER:
            raise ServiceError(f"Cevap {MIN_ANSWER}-{MAX_ANSWER} karakter olmalı (şu an {len(answer)}).")
        if q["status"] == "pending" and q["trendyol_answer_id"] and answer == q["draft"]:
            raise ServiceError("Trendyol bu yanıtı reddetti. Yeniden göndermeden önce düzenle.")
        problems = assistant.policy_problems(answer)
        if problems:
            raise ServiceError("Trendyol bunu reddeder: cevapta " + ", ".join(problems) + " var. Çıkarıp tekrar yaz.")
        store = self.store.store(owner_id)
        if q["submission_seller_id"] and q["submission_seller_id"] != store["seller_id"]:
            raise ServiceError("Bu soru önceki Trendyol mağazasına ait.", 409)
        client = self.client_for(store)
        if not self.store.claim(owner_id, question_id, "sending"):
            raise ServiceError("Bu soru zaten işlenmiş.", 409)
        try:
            answer_id = await client.answer(question_id, answer)
        except TrendyolError as exc:
            if exc.status in (400, 404, 409, 422):
                # usually: no longer waiting (answered in the seller panel or expired)
                self.store.update_question(owner_id, question_id, status="failed", error=str(exc)[:300])
            else:
                self.store.update_question(owner_id, question_id, status="pending")
            raise ServiceError(str(exc), 502) from None
        await self._record_submission(store, question_id, answer, answer_id)
        return self.store.question(owner_id, question_id)

    async def skip(self, owner_id: int, question_id: int) -> dict:
        self.check_question_scope(question_id)
        if not self.store.claim(owner_id, question_id, "skipped"):
            raise ServiceError("Bu soru zaten işlenmiş.", 409)
        await self._refresh(owner_id, question_id, "⏭ Atlandı (Trendyol panelinden cevaplayabilirsin)")
        return self.store.question(owner_id, question_id)

    async def _refresh(self, owner_id: int, question_id: int, status_line: str,
                       keyboard: list | None = None) -> bool:
        q = self.store.question(owner_id, question_id)
        if not q or not q["tg_message_id"]:
            return False
        try:
            await self.api("editMessageText", chat_id=owner_id, message_id=q["tg_message_id"],
                           text=render(q, status_line), parse_mode="HTML", disable_web_page_preview=True,
                           reply_markup={"inline_keyboard": keyboard or []})
        except TelegramError:
            return False
        return True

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
        if "pre_checkout_query" in update:
            await self.on_pre_checkout(update["pre_checkout_query"])
        elif "callback_query" in update:
            await self.on_callback(update["callback_query"])
        elif "message" in update:
            await self.on_message(update["message"])

    async def on_callback(self, cb: dict) -> None:
        owner_id = cb["from"]["id"]
        action, _, raw_id = (cb.get("data") or "").partition(":")
        notice = ""
        try:
            question_id = int(raw_id)
            self.check_question_scope(question_id)
            if action == "ok":
                await self.send_answer(owner_id, question_id)
                notice = "Gönderildi · Trendyol yayın onayı bekleniyor"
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

        if message.get("successful_payment"):
            self.store.ensure_store(owner_id, name)
            await self.on_payment(owner_id, message["successful_payment"])
            return
        if command == "/paysupport":
            await self._reply(owner_id, (
                "Ödeme desteği: <b>@" + html.escape(self.settings.support_username) + "</b> adresine yaz, "
                "Telegram kullanıcı adını ve sorunu ekle. Aboneliği iptal etmek için: Telegram → Ayarlar → "
                "Yıldızlarım → Abonelikler. İade koşulları: " + self.settings.webapp_url + "/sartlar"))
            return

        if command == "/start":
            store, created = self.store.ensure_store(owner_id, name)
            self.store.update_store(owner_id, chat_ready=1)
            if created:
                await self._tell_admins(f"👋 Yeni kullanıcı: {name or owner_id} (id {owner_id})")
            await self._reply(owner_id, (
                f"Merhaba! Ben <b>{self.settings.product_name}</b>.\n\n"
                "Trendyol mağazana gelen müşteri sorularını birkaç dakikada fark ediyorum, ürün bilgilerine "
                "bakarak cevap taslağı yazıp buraya gönderiyorum. Tek tuşla onaylayabilirsin; Trendyol’da "
                "yayınlanınca durumunu burada görürsün.\n\n"
                "<b>Kurulum 5 dakika:</b>\n"
                "1. Paneli aç → Trendyol entegrasyon bilgilerini gir\n"
                "2. Kargo, iade, beden kurallarını yaz (hazır şablon var)\n"
                "3. Dene sekmesinde örnek bir soru sor\n"
                "4. Taramayı başlat — yeni sorular buraya gelir\n\n"
                f"İlk {self.settings.trial_days} gün ücretsiz, kart gerekmez."),
                reply_markup=self._panel_markup())
            return
        if command in ("/uzat", "/liste", "/iade", "/gelir") and owner_id in self.settings.admin_ids:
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
        if command == "/abonelik":
            await self._send_plan(owner_id)
            return
        if command == "/durum":
            v = self.view(owner_id)
            await self._reply(owner_id, (
                f"Mağaza: {'bağlı ✅' if v['connected'] else 'bağlı değil'} · "
                f"Tarama: {'açık' if v['active'] else 'kapalı'} · Mod: "
                f"{'otomatik' if v['mode'] == 'auto' else 'onaylı'}\n"
                f"Son 7 gün: {v['week']['answered']} cevap ({v['week']['auto']} otomatik), "
                f"{v['week']['pending']} onay, {v['week']['submitted']} yayın teyidi bekliyor\n"
                f"Kalan gün: {v['days_left']}"
                + (f"\n⚠️ {html.escape(v['last_error'])}" if v["last_error"] else "")))
            return
        if command:
            await self._reply(owner_id, "Komutlar: /panel · /durum · /abonelik · /iptal · /paysupport")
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
            await self._reply(owner_id, "📨 Trendyol’a gönderildi. Yayın onayı bekleniyor.")
            return
        await self._reply(owner_id, "Yeni sorular geldikçe buraya gönderiyorum. Ayarlar için /panel")

    async def _send_plan(self, owner_id: int) -> None:
        v = self.view(owner_id)
        state = {"paid": f"Aboneliğin aktif, {v['days_left']} gün kaldı.",
                 "trial": f"Ücretsiz denemedesin, {v['days_left']} gün kaldı.",
                 "expired": "Süren doldu, yeni sorular taranmıyor.",
                 "none": "Mağazanı bağladığında ücretsiz deneme başlar."}[v["plan"]]
        text = f"<b>Abonelik</b>\n{state}\n\nFiyat: {html.escape(self.settings.price_text)}"
        markup = None
        if self.settings.stars_price and self.store.active_subscription(owner_id, int(time.time())):
            text += "\n⭐ Yıldız aboneliğin açık. Yönetim ve iptal: Telegram → Ayarlar → Yıldızlarım → Abonelikler."
        elif self.settings.stars_price:
            try:
                link = await self.invoice_link(owner_id)
            except (ServiceError, TelegramError) as exc:
                log.warning("Fatura bağlantısı oluşturulamadı: %s", exc)
            else:
                text += f"\n⭐ Telegram Yıldızları ile: ayda {self.settings.stars_price} ⭐, otomatik yenilenir."
                markup = {"inline_keyboard": [[{"text": f"⭐ {self.settings.stars_price} ile abone ol", "url": link}]]}
        if self.settings.payment_text:
            text += "\n\n" + html.escape(self.settings.payment_text)
        await self._reply(owner_id, text, **({"reply_markup": markup} if markup else {}))

    async def _admin(self, admin_id: int, command: str, args: list[str]) -> None:
        now = int(time.time())
        if command == "/gelir":
            lines = []
            for label, days in (("7 gün", 7), ("30 gün", 30)):
                rev = self.store.revenue(now - days * 86400)
                parts = [f"{total} {cur} ({n} ödeme)" for cur, (total, n) in rev.items()] or ["0"]
                lines.append(f"{label}: " + ", ".join(parts))
            paying = sum(1 for s in self.store.stores() if s["paid_until"] > now)
            trial = sum(1 for s in self.store.stores() if s["paid_until"] <= now < s["trial_until"])
            lines.append(f"Aktif abone: {paying} · Denemede: {trial}")
            await self._reply(admin_id, html.escape("\n".join(lines)))
            return
        if command == "/iade":
            try:
                target, charge_id = int(args[0]), args[1]
            except (IndexError, ValueError):
                await self._reply(admin_id, "Kullanım: /iade &lt;kullanıcı_id&gt; &lt;charge_id&gt;")
                return
            paid = self.store.payment(charge_id)
            if not paid or paid["owner_id"] != target or paid["refunded"]:
                await self._reply(admin_id, "Bu kullanıcıya ait, iade edilmemiş böyle bir ödeme yok.")
                return
            try:
                await self.api("refundStarPayment", user_id=target, telegram_payment_charge_id=charge_id)
            except TelegramError as exc:
                await self._reply(admin_id, f"İade başarısız: {html.escape(exc.description)}")
                return
            self.store.mark_refunded(charge_id)
            store = self.store.store(target)
            # keep what the remaining, unrefunded payments still cover (e.g. refunding a duplicate subscription)
            self.store.update_store(target, paid_until=min(store["paid_until"],
                                                           max(now, self.store.covered_until(target))))
            if paid["recurring"]:
                try:  # a refund alone may leave the subscription renewing next month
                    await self.api("editUserStarSubscription", user_id=target,
                                   telegram_payment_charge_id=charge_id, is_canceled=True)
                except TelegramError as exc:
                    log.warning("Abonelik iptal edilemedi (%s): %s", charge_id, exc.description)
            still_paid = self.store.store(target)["paid_until"] > now
            await self._reply(admin_id, f"İade edildi: {target} · {paid['amount']} {paid['currency']}")
            await self._notify(target, "↩️ Ödemen iade edildi." + (" Önceki aboneliğin devam ediyor."
                                                                  if still_paid else " Abonelik sona erdi."))
            return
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
        self.store.update_store(target, paid_until=paid_until, expiry_notified=0)  # a paused store stays paused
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
