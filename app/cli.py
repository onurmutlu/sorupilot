"""Operator commands.

    python -m app.cli keygen                       # new ENCRYPTION_KEY
    python -m app.cli setup                        # webhook (if TELEGRAM_MODE=webhook) + Panel button + commands
    python -m app.cli trendyol SELLER_ID KEY SECRET  # test a store's Trendyol credentials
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


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("keygen")
    sub.add_parser("setup")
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
    else:
        asyncio.run(setup(Settings.from_env()))


if __name__ == "__main__":
    main()
