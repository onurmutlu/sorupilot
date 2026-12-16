"""Operator commands.

    python -m app.cli keygen                       # new ENCRYPTION_KEY
    python -m app.cli setup                        # webhook (if TELEGRAM_MODE=webhook) + Panel button + commands
    python -m app.cli trendyol SELLER_ID KEY SECRET  # test a store's Trendyol credentials
    python -m app.cli check                        # real calls: storage, Telegram, AI
"""
from __future__ import annotations

import argparse
import asyncio

from .config import Settings
from .crypto import new_key
from .trendyol import TrendyolClient, TrendyolError

COMMANDS = [
    {"command": "panel", "description": "Paneli aç: mağaza bağla, ayarlar"},
    {"command": "durum", "description": "Bağlantı, abonelik ve son 7 gün"},
    {"command": "abonelik", "description": "Abonelik durumu ve ödeme"},
    {"command": "iptal", "description": "Cevap düzenlemeyi iptal et"},
    {"command": "paysupport", "description": "Ödeme desteği"},
]


async def setup(settings: Settings) -> None:
    from .telegram import BotAPI
    api = BotAPI(settings.bot_token)
    try:
        me = await api("getMe")
        if settings.telegram_mode == "webhook":
            await api("setWebhook", url=f"{settings.webapp_url}/telegram/webhook",
                      secret_token=settings.webhook_secret, allowed_updates=["message", "callback_query", "pre_checkout_query"])
        else:
            await api("deleteWebhook")
        await api("setChatMenuButton", menu_button={"type": "web_app", "text": "Panel",
                                                    "web_app": {"url": settings.webapp_url + "/app"}})
        await api("setMyCommands", commands=COMMANDS)
        print(f"@{me['username']} hazır ({settings.telegram_mode}): Panel butonu ve komutlar ayarlandı.")
    finally:
        await api.close()


async def check_trendyol(seller_id: str, key: str, secret: str, integrator: str) -> None:
    client = TrendyolClient(seller_id, key, secret, integrator=integrator)
    try:
        questions = await client.waiting_questions()
        print(f"Bağlantı başarılı. Cevap bekleyen soru: {len(questions)}")
        for q in questions[:5]:
            print(f"  #{q['id']} {q['product_name'][:40]}: {q['text'][:80]}")
    except TrendyolError as exc:
        print(f"Hata: {exc}")
    finally:
        await client.close()


async def check(settings: Settings) -> bool:
    """Try the things a deploy most often gets wrong, with real calls."""
    from . import assistant
    from .llm import make_llm
    from .store import Store
    from .telegram import BotAPI

    ok = True

    def report(name: str, good: bool, detail: str) -> None:
        nonlocal ok
        ok = ok and good
        print(f"{'OK  ' if good else 'HATA'} {name}: {detail}")

    try:
        Store(settings.db_path).update_store(0, last_error="")
        report("Veritabanı", True, settings.db_path)
    except Exception as exc:
        report("Veritabanı", False, f"{settings.db_path} yazılamıyor ({exc})")

    api = BotAPI(settings.bot_token)
    try:
        me = await api("getMe")
        same = not settings.bot_username or settings.bot_username.lower() == me["username"].lower()
        report("Telegram", same, f"@{me['username']}" + ("" if same else " (BOT_USERNAME farklı!)"))
        if settings.telegram_mode == "webhook":
            info = await api("getWebhookInfo")
            expected = f"{settings.webapp_url}/telegram/webhook"
            report("Webhook", info.get("url") == expected,
                   info.get("last_error_message") or info.get("url") or "kurulu değil, 'setup' çalıştır")
    except Exception as exc:
        report("Telegram", False, str(exc))
    finally:
        await api.close()

    llm = make_llm(settings.llm_provider, settings.llm_api_key, settings.llm_model)
    try:
        if settings.llm_provider == "echo":
            report("Yapay zekâ", False, "LLM_PROVIDER=echo, gerçek model kullanılmıyor")
        else:
            store = {"store_name": "Deneme", "rules": "Kargo: 2 iş günü içinde kargoya verilir."}
            question = {"text": "Ne zaman kargoya verilir?", "product_name": "Deneme ürünü"}
            raw = await llm(assistant.system_prompt(store),
                            [{"role": "user", "content": assistant.question_message(question, None)}])
            draft = assistant.parse(raw)
            report("Yapay zekâ", bool(draft.answer), draft.answer or draft.note)
    except Exception as exc:
        report("Yapay zekâ", False, f"{settings.llm_model}: {exc}")
    finally:
        await llm.close()
    return ok


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("keygen")
    sub.add_parser("setup")
    sub.add_parser("check")
    t = sub.add_parser("trendyol")
    t.add_argument("seller_id")
    t.add_argument("api_key")
    t.add_argument("api_secret")
    t.add_argument("--integrator", default="SiyahKare")
    args = parser.parse_args()
    if args.cmd == "keygen":
        print(new_key())
    elif args.cmd == "trendyol":
        asyncio.run(check_trendyol(args.seller_id, args.api_key, args.api_secret, args.integrator))
    elif args.cmd == "check":
        raise SystemExit(0 if asyncio.run(check(Settings.from_env())) else 1)
    else:
        asyncio.run(setup(Settings.from_env()))


if __name__ == "__main__":
    main()
