"""FastAPI app: seller panel (Telegram Mini App + web login), its API, the Telegram webhook and the poller."""
from __future__ import annotations

import asyncio
import contextlib
import csv
import io
import hmac
import html
import logging
import time
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import initdata, webauth, assistant, retrieval, intents, weekly, costs
from .config import Settings
from .crypto import Vault
from .llm import make_llm
from .service import ServiceError, SoruPilot
from .store import Store
from .telegram import BotAPI, TelegramError

log = logging.getLogger("sorupilot")
WEBAPP_DIR = Path(__file__).resolve().parents[1] / "webapp"


class Connect(BaseModel):
    seller_id: str = Field(min_length=1, max_length=20)
    api_key: str = Field(min_length=1, max_length=200)
    api_secret: str = Field(min_length=1, max_length=200)


class StoreSettings(BaseModel):
    store_name: str = Field("", max_length=64)
    mode: str = Field("approve", pattern="^(approve|auto)$")
    rules: str = Field("", max_length=4000)
    tone: str = Field("", max_length=300)
    signature: str = Field("", max_length=100)


class KnowledgeEntry(BaseModel):
    title: str = Field(min_length=1, max_length=80)
    facts: str = Field(min_length=3, max_length=1500)


class ReplyTemplate(BaseModel):
    title: str = Field(min_length=1, max_length=80)
    answer: str = Field(min_length=10, max_length=2000)


class Toggle(BaseModel):
    active: bool


class Answer(BaseModel):
    text: str | None = Field(None, max_length=2000)


class Try(BaseModel):
    question: str = Field(min_length=3, max_length=1000)
    product_main_id: str = Field("", max_length=100)


class TelegramLogin(BaseModel):
    id: int
    auth_date: int
    hash: str
    first_name: str | None = None
    last_name: str | None = None
    username: str | None = None
    photo_url: str | None = None


async def _poll_loop(service: SoruPilot) -> None:
    while True:
        try:
            await service.poll_all()
        except Exception:
            log.exception("Tarama döngüsü hatası")
        await asyncio.sleep(15)


async def _telegram_loop(service: SoruPilot, api) -> None:
    """getUpdates long polling, for running without a public HTTPS URL."""
    with contextlib.suppress(TelegramError):
        await api("deleteWebhook")
    offset = 0
    while True:
        try:
            updates = await api("getUpdates", offset=offset, timeout=30,
                                allowed_updates=["message", "callback_query", "pre_checkout_query"])
        except TelegramError as exc:
            await asyncio.sleep(max(exc.retry_after, 5))
            continue
        for update in updates:
            offset = update["update_id"] + 1
            try:
                await service.on_update(update)
            except Exception:
                log.exception("Telegram güncellemesi işlenemedi")


def create_app(settings: Settings | None = None, store: Store | None = None, api=None, llm=None,
               trendyol_factory=None, background: bool = True) -> FastAPI:
    settings = settings or Settings.from_env()
    store = store or Store(settings.db_path)
    own_api, own_llm = api is None, llm is None
    api = api or BotAPI(settings.bot_token)
    llm = llm or make_llm(settings.llm_provider, settings.llm_api_key, settings.llm_model)
    service = SoruPilot(api, llm, settings, store, Vault(settings.encryption_key), trendyol_factory=trendyol_factory)

    @contextlib.asynccontextmanager
    async def lifespan(_app):
        tasks = []
        if background:
            tasks.append(asyncio.create_task(_poll_loop(service)))
            if settings.telegram_mode == "polling":
                tasks.append(asyncio.create_task(_telegram_loop(service, api)))
        try:
            yield
        finally:
            for task in tasks:
                task.cancel()
            await service.close()
            if own_api:
                await api.close()
            if own_llm:
                await llm.close()

    app = FastAPI(title=settings.product_name, lifespan=lifespan, docs_url=None, redoc_url=None)
    app.state.service = service

    def owner(init_data: str | None, authorization: str | None) -> int:
        """Inside Telegram: Mini App initData. On the web: a session from Telegram Login."""
        if init_data:
            try:
                user = initdata.validate(init_data, settings.bot_token, settings.init_data_max_age)
            except initdata.InvalidInitData:
                raise HTTPException(401, "Telegram oturumu doğrulanamadı. Paneli yeniden aç.") from None
            name = " ".join(x for x in (user.get("first_name"), user.get("last_name")) if x)
            store.ensure_store(user["id"], name)
            return user["id"]
        if authorization and authorization.startswith("Bearer "):
            try:
                user_id = webauth.read_session(authorization[7:], settings.bot_token)
            except webauth.AuthError as exc:
                raise HTTPException(401, str(exc)) from None
            store.ensure_store(user_id)
            return user_id
        raise HTTPException(401, "Giriş yapman gerekiyor.")

    @app.exception_handler(ServiceError)
    async def service_error(_request: Request, exc: ServiceError):
        return JSONResponse({"detail": str(exc)}, status_code=exc.status)

    @app.get("/health")
    async def health():
        return {"ok": True}

    @app.get("/api/public")
    async def public():
        return {"product_name": settings.product_name, "bot_username": settings.bot_username,
                "trial_days": settings.trial_days, "price_text": settings.price_text,
                "stars_price": settings.stars_price, "operator_name": settings.operator_name,
                "contact_email": settings.contact_email, "support_username": settings.support_username}

    @app.post("/api/auth/telegram")
    async def telegram_login(body: TelegramLogin):
        try:
            user = webauth.verify_login(body.model_dump(), settings.bot_token)
        except webauth.AuthError as exc:
            raise HTTPException(401, str(exc)) from None
        store.ensure_store(user["id"], " ".join(x for x in (user["first_name"], user["last_name"]) if x))
        return {"token": webauth.issue_session(user["id"], settings.bot_token)}

    @app.get("/api/me")
    async def me(x_telegram_init_data: str | None = Header(None), authorization: str | None = Header(None)):
        user_id = owner(x_telegram_init_data, authorization)
        return {**service.view(user_id), "is_admin": user_id in settings.admin_ids}

    @app.post("/api/connect")
    async def connect(body: Connect, x_telegram_init_data: str | None = Header(None),
                      authorization: str | None = Header(None)):
        return await service.connect(owner(x_telegram_init_data, authorization),
                                     body.seller_id, body.api_key, body.api_secret)

    @app.post("/api/disconnect")
    async def disconnect(x_telegram_init_data: str | None = Header(None), authorization: str | None = Header(None)):
        return service.disconnect(owner(x_telegram_init_data, authorization))

    @app.put("/api/settings")
    async def update_settings(body: StoreSettings, x_telegram_init_data: str | None = Header(None),
                              authorization: str | None = Header(None)):
        owner_id = owner(x_telegram_init_data, authorization)
        store.update_settings(owner_id, body.model_dump())
        return service.view(owner_id)

    @app.post("/api/active")
    async def set_active(body: Toggle, x_telegram_init_data: str | None = Header(None),
                         authorization: str | None = Header(None)):
        return service.set_active(owner(x_telegram_init_data, authorization), body.active)

    @app.post("/api/check-now")
    async def check_now(x_telegram_init_data: str | None = Header(None), authorization: str | None = Header(None)):
        owner_id = owner(x_telegram_init_data, authorization)
        view = service.view(owner_id)
        if view["plan"] not in ("trial", "paid"):
            raise ServiceError("Aboneliğin aktif değil.", 402)
        new = await service.poll_store(owner_id)
        view = service.view(owner_id)
        view["new_questions"] = new
        return view

    @app.get("/api/knowledge")
    async def knowledge(x_telegram_init_data: str | None = Header(None), authorization: str | None = Header(None)):
        return store.knowledge_entries(owner(x_telegram_init_data, authorization))

    @app.put("/api/knowledge")
    async def save_knowledge(body: KnowledgeEntry, x_telegram_init_data: str | None = Header(None), authorization: str | None = Header(None)):
        owner_id = owner(x_telegram_init_data, authorization)
        title, facts = body.title.strip(), body.facts.strip()
        if not title or len(facts) < 3 or assistant.policy_problems(facts):
            raise HTTPException(400, "Geçersiz mağaza bilgisi.")
        if not store.save_knowledge(owner_id, title, facts):
            raise HTTPException(409, "En fazla 100 bilgi kaydı.")
        return store.knowledge_entries(owner_id)

    @app.delete("/api/knowledge")
    async def delete_knowledge(title: str, x_telegram_init_data: str | None = Header(None), authorization: str | None = Header(None)):
        owner_id = owner(x_telegram_init_data, authorization)
        if not store.delete_knowledge(owner_id, title):
            raise HTTPException(404, "Bilgi bulunamadı.")
        return store.knowledge_entries(owner_id)

    @app.get("/api/templates/suggest")
    async def suggest_templates(question_id: int, x_telegram_init_data: str | None = Header(None),
                                authorization: str | None = Header(None)):
        owner_id = owner(x_telegram_init_data, authorization)
        question = store.question(owner_id, question_id)
        if not question:
            raise HTTPException(404, "Soru bulunamadı.")
        return retrieval.suggest(question["text"], store.reply_templates(owner_id))

    @app.get("/api/templates")
    async def templates(x_telegram_init_data: str | None = Header(None), authorization: str | None = Header(None)):
        return store.reply_templates(owner(x_telegram_init_data, authorization))

    @app.put("/api/templates")
    async def save_template(body: ReplyTemplate, x_telegram_init_data: str | None = Header(None),
                            authorization: str | None = Header(None)):
        owner_id = owner(x_telegram_init_data, authorization)
        title, answer = body.title.strip(), body.answer.strip()
        if not title or len(answer) < 10 or assistant.policy_problems(answer):
            raise HTTPException(400, "Şablon boş, kısa veya platform kurallarına aykırı.")
        if not store.save_reply_template(owner_id, title, answer):
            raise HTTPException(409, "En fazla 100 şablon saklanabilir.")
        return store.reply_templates(owner_id)

    @app.delete("/api/templates")
    async def delete_template(title: str, x_telegram_init_data: str | None = Header(None),
                              authorization: str | None = Header(None)):
        owner_id = owner(x_telegram_init_data, authorization)
        if not store.delete_reply_template(owner_id, title):
            raise HTTPException(404, "Şablon bulunamadı.")
        return store.reply_templates(owner_id)

    @app.get("/api/analytics")
    async def analytics(days: int = 30, x_telegram_init_data: str | None = Header(None),
                        authorization: str | None = Header(None)):
        if days not in (7, 14, 30, 90):
            raise HTTPException(400, "Gün aralığı 7, 14, 30 veya 90 olmalı.")
        owner_id = owner(x_telegram_init_data, authorization)
        now = int(time.time())
        since = now - days * 86400
        totals = store.stats(owner_id, since)
        series = store.daily_stats(owner_id, since, now + 1)
        questions = sum(totals.values())
        answered = totals.get("answered", 0) + totals.get("auto_answered", 0) + totals.get("legacy_answered", 0)
        return {
            "period_days": days,
            "totals": {"questions": questions, "answered": answered,
                       "pending": totals.get("pending", 0), "failed": totals.get("error", 0) + totals.get("failed", 0),
                       "answer_rate": round(answered / questions * 100, 1) if questions else 0},
            "daily": series,
        }

    @app.get("/api/admin/metrics")
    async def admin_metrics(x_telegram_init_data: str | None = Header(None), authorization: str | None = Header(None)):
        user_id = owner(x_telegram_init_data, authorization)
        if user_id not in settings.admin_ids:
            raise HTTPException(403, "Yetkisiz erişim.")
        return JSONResponse(store.admin_metrics(int(time.time())), headers={"Cache-Control": "no-store"})

    @app.get("/api/billing")
    async def billing(x_telegram_init_data: str | None = Header(None), authorization: str | None = Header(None)):
        owner_id = owner(x_telegram_init_data, authorization)
        account = store.store(owner_id)
        now = int(time.time())
        rows = store.payments(owner_id, 100)
        return {"plan": service.view(owner_id)["plan"], "paid_until": account["paid_until"],
                "trial_until": account["trial_until"], "active": max(account["paid_until"], account["trial_until"]) > now,
                "payments": [{k: p[k] for k in ("amount", "currency", "recurring", "paid_until", "refunded", "created_at")} for p in rows],
                "history_limit": 100}

    @app.get("/api/analytics/ai-usage")
    async def ai_usage(days: int = 30, x_telegram_init_data: str | None = Header(None), authorization: str | None = Header(None)):
        if days not in (7, 14, 30, 90):
            raise HTTPException(400, "Geçersiz dönem.")
        rows = store.ai_usage(owner(x_telegram_init_data, authorization), int(time.time()) - days * 86400)
        return {"period_days": days, "models": rows, "cost_usd": costs.estimate(rows, settings.ai_pricing_json) if rows else None, "cost_is_estimate": True}

    @app.get("/api/analytics/weekly")
    async def weekly_report(x_telegram_init_data: str | None = Header(None), authorization: str | None = Header(None)):
        return weekly.report(store, owner(x_telegram_init_data, authorization), int(time.time()))

    @app.get("/api/analytics/intents")
    async def analytics_intents(days: int = 30, x_telegram_init_data: str | None = Header(None),
                                authorization: str | None = Header(None)):
        if days not in (7, 14, 30, 90):
            raise HTTPException(400, "Geçersiz dönem.")
        owner_id = owner(x_telegram_init_data, authorization)
        rows = store.intent_questions(owner_id, int(time.time()) - days * 86400)
        return {**intents.summarize(rows[:5000]), "period_days": days, "truncated": len(rows) > 5000}

    @app.get("/api/analytics/products")
    async def analytics_products(days: int = 30, x_telegram_init_data: str | None = Header(None),
                                 authorization: str | None = Header(None)):
        if days not in (7, 14, 30, 90):
            raise HTTPException(400, "Gün aralığı 7, 14, 30 veya 90 olmalı.")
        owner_id = owner(x_telegram_init_data, authorization)
        since = int(time.time()) - days * 86400
        return {"period_days": days, "products": store.product_stats(owner_id, since, 20)}

    @app.get("/api/questions/export.csv")
    async def export_questions(x_telegram_init_data: str | None = Header(None),
                               authorization: str | None = Header(None)):
        owner_id = owner(x_telegram_init_data, authorization)
        rows = store.recent_questions(owner_id, 5000)
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(["id", "created_at", "product", "question", "draft", "final_answer", "status", "note"])
        def safe_cell(value):
            value = str(value or "")
            return "'" + value if (value.startswith(("\t", "\r", "\n")) or value.lstrip().startswith(("=", "+", "-", "@"))) else value
        for row in rows:
            writer.writerow([safe_cell(row[k]) for k in
                             ("id", "created_at", "product_name", "text", "draft", "final_answer", "status", "note")])
        return Response("\ufeff" + output.getvalue(), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": 'attachment; filename="sorupilot-questions.csv"',
                                 "Cache-Control": "no-store"})

    @app.get("/api/questions")
    async def questions(x_telegram_init_data: str | None = Header(None), authorization: str | None = Header(None)):
        rows = store.recent_questions(owner(x_telegram_init_data, authorization))
        keys = ("id", "text", "product_name", "web_url", "draft", "confident", "note", "status", "final_answer",
                "error", "created_at")
        return [{**{k: r[k] for k in keys},
                 "publication_confirmed": r["status"] in {"answered", "auto_answered"}
                 and bool(r["trendyol_answer_id"]),
                 "revision_required": r["status"] == "pending" and bool(r["trendyol_answer_id"])} for r in rows]

    @app.post("/api/questions/{question_id}/send")
    async def send(question_id: int, body: Answer, x_telegram_init_data: str | None = Header(None),
                   authorization: str | None = Header(None)):
        return await service.send_answer(owner(x_telegram_init_data, authorization), question_id, body.text)

    @app.post("/api/questions/{question_id}/skip")
    async def skip(question_id: int, x_telegram_init_data: str | None = Header(None),
                   authorization: str | None = Header(None)):
        return await service.skip(owner(x_telegram_init_data, authorization), question_id)

    @app.post("/api/subscribe")
    async def subscribe(x_telegram_init_data: str | None = Header(None), authorization: str | None = Header(None)):
        try:
            link = await service.invoice_link(owner(x_telegram_init_data, authorization))
        except TelegramError as exc:
            raise ServiceError(f"Ödeme bağlantısı oluşturulamadı: {exc.description}", 502) from None
        return {"invoice_link": link}

    @app.post("/api/report")
    async def free_report(x_telegram_init_data: str | None = Header(None), authorization: str | None = Header(None)):
        return await service.report(owner(x_telegram_init_data, authorization))

    @app.post("/api/try")
    async def try_draft(body: Try, x_telegram_init_data: str | None = Header(None),
                        authorization: str | None = Header(None)):
        return await service.playground(owner(x_telegram_init_data, authorization), body.question,
                                        body.product_main_id)

    @app.post("/telegram/webhook")
    async def webhook(request: Request, x_telegram_bot_api_secret_token: str | None = Header(None)):
        if settings.telegram_mode != "webhook" or not hmac.compare_digest(
                x_telegram_bot_api_secret_token or "", settings.webhook_secret):
            raise HTTPException(403)
        try:
            await service.on_update(await request.json())
        except Exception:
            log.exception("Webhook işlenemedi")
        return {"ok": True}  # never make Telegram redeliver a button press twice

    @app.get("/")
    async def site():
        return FileResponse(WEBAPP_DIR / "site.html", headers={"Cache-Control": "no-cache"})

    @app.get("/gizlilik")
    @app.get("/sartlar")
    async def legal(request: Request):
        name = request.url.path.strip("/")
        page = (WEBAPP_DIR / "legal" / f"{name}.html").read_text(encoding="utf-8")
        for key, value in {"{{operator}}": settings.operator_name, "{{product}}": settings.product_name,
                           "{{email}}": settings.contact_email or "—", "{{support}}": settings.support_username,
                           "{{url}}": settings.webapp_url, "{{trial_days}}": str(settings.trial_days)}.items():
            page = page.replace(key, html.escape(value))
        return HTMLResponse(page, headers={"Cache-Control": "no-cache"})

    @app.get("/ucretsiz-rapor")
    @app.get("/rapor")
    async def report_page():
        return FileResponse(WEBAPP_DIR / "rapor.html", headers={"Cache-Control": "no-cache"})

    @app.get("/app")
    @app.get("/panel")
    async def panel():
        return FileResponse(WEBAPP_DIR / "index.html", headers={"Cache-Control": "no-cache"})

    app.mount("/static", StaticFiles(directory=WEBAPP_DIR), name="static")
    return app


def app() -> FastAPI:  # `uvicorn app.main:app --factory`
    logging.basicConfig(level=logging.INFO)
    return create_app()
