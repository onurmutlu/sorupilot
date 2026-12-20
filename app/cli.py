"""Operator commands.

    python -m app.cli keygen                       # new ENCRYPTION_KEY
    python -m app.cli setup                        # webhook (if TELEGRAM_MODE=webhook) + Panel button + commands
    TRENDYOL_ENVIRONMENT=stage TRENDYOL_STAGE_QUESTION_ID=ID python -m app.cli trendyol SELLER_ID  # hidden prompts
"""
from __future__ import annotations

import argparse
import asyncio
import getpass
import re
import warnings

from .config import ConfigError, PROD_TRENDYOL_URL, Settings, stage_question_id_from_env, trendyol_target_from_env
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


async def check_trendyol(seller_id: str, key: str, secret: str, integrator: str, *, base_url: str, question_id: int | None = None) -> int:
    client = TrendyolClient(seller_id, key, secret, integrator=integrator, base_url=base_url)
    try:
        if question_id is None:
            waiting = bool(await client.waiting_questions(size=1))
        else:
            question = await client.question_by_id(question_id)
            waiting = question["status"] == "WAITING_FOR_ANSWER"
    except TrendyolError as exc:
        if exc.auth_failed:
            print(f"Bağlantı reddedildi (HTTP {exc.status}). IP yetkisini ve hesap bilgilerini kontrol et.")
        elif exc.status:
            print(f"Trendyol bağlantı kontrolü başarısız (HTTP {exc.status}).")
        else:
            print("Trendyol bağlantısı doğrulanamadı.")
        return 1
    finally:
        await client.close()
    if question_id is None:
        print("Bağlantı başarılı. Cevap bekleyen soru " + ("var." if waiting else "dönmedi."))
    else:
        print("Bağlantı başarılı. Seçili test sorusu " + ("cevap bekliyor." if waiting else "cevap beklemiyor."))
    return 0


def _read_hidden_credentials() -> tuple[str, str]:
    # Never fall back to a terminal that echoes entered API credentials.
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        return getpass.getpass("API Key: "), getpass.getpass("API Secret: ")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("keygen")
    sub.add_parser("setup")
    t = sub.add_parser("trendyol")
    t.add_argument("seller_id")
    t.add_argument("api_key", nargs="?")
    t.add_argument("api_secret", nargs="?")
    t.add_argument("--integrator", default="SiyahKare")
    args = parser.parse_args(argv)
    if args.cmd == "keygen":
        print(new_key())
    elif args.cmd == "trendyol":
        try:
            environment, base_url = trendyol_target_from_env()
            stage_id = stage_question_id_from_env() if environment == "stage" else None
        except ConfigError as exc:
            parser.error(str(exc))
        if environment == "production" and base_url != PROD_TRENDYOL_URL:
            parser.error("Canlı bağlantı kontrolü yalnızca resmi Trendyol API adresini kullanabilir")
        if not re.fullmatch(r"[0-9]+", args.seller_id):
            parser.error("Satıcı ID sadece rakamlardan oluşmalı")
        if not re.fullmatch(r"[A-Za-z0-9]{1,30}", args.integrator):
            parser.error("Entegratör adı 1–30 harf/rakam olmalı")
        if (args.api_key is None) != (args.api_secret is None):
            parser.error("İki anahtarı da komut satırından çıkarıp gizli istemde girin")
        if environment == "stage" and args.api_key is not None:
            parser.error("Stage anahtarlarını komut satırına yazmayın; gizli istemde girin")
        try:
            key, secret = ((args.api_key, args.api_secret) if args.api_key is not None
                           else _read_hidden_credentials())
        except (getpass.GetPassWarning, EOFError, KeyboardInterrupt):
            parser.exit(2, "Gizli giriş yapılamadı; etkileşimli bir terminal kullanın.\n")
        if not key.strip() or not secret.strip():
            parser.error("API Key ve API Secret boş olamaz")
        print(f"Trendyol bağlantı kontrolü: {environment}")
        return asyncio.run(check_trendyol(args.seller_id, key, secret, args.integrator, base_url=base_url, question_id=stage_id))
    else:
        asyncio.run(setup(Settings.from_env()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
