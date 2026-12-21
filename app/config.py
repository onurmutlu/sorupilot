"""Settings from the environment."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass


class ConfigError(ValueError):
    pass


def _bool(value: str | None, default: bool = False) -> bool:
    if value is None or not value.strip():
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


@dataclass(frozen=True)
class Settings:
    bot_token: str
    webhook_secret: str
    webapp_url: str
    encryption_key: str                       # Fernet key; encrypts sellers' Trendyol API keys at rest
    product_name: str = "SoruPilot"
    bot_username: str = ""
    telegram_mode: str = "webhook"            # webhook | polling (polling: local runs without a public URL)
    # AI
    llm_provider: str = "groq"                # groq | cerebras | anthropic | openai | echo (development only)
    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-120b"
    cerebras_api_key: str = ""                # with groq: backup when Groq hits its rate limit
    cerebras_model: str = "gpt-oss-120b"
    llm_api_key: str = ""                     # anthropic | openai
    llm_model: str = "claude-haiku-5-5"       # anthropic | openai
    # Trendyol
    trendyol_base_url: str = "https://apigw.trendyol.com"
    integrator_name: str = "SiyahKare"        # User-Agent: "{sellerId} - {integrator_name}"
    poll_interval: int = 120                  # seconds between question checks per store
    # plans: Telegram Stars monthly subscription (automatic) and/or IBAN by hand, extended with /uzat
    trial_days: int = 7
    price_text: str = "Aylık 990 TL"
    payment_text: str = ""                    # shown when the trial ends: IBAN, Shopier link, contact
    stars_price: int = 0                      # monthly Telegram Stars subscription; 0 = Stars payments off
    operator_name: str = "SiyahKare"          # shown on the site and legal pages
    contact_email: str = ""
    support_username: str = "SiyahKare"       # Telegram username for /paysupport and the site
    admin_ids: frozenset[int] = frozenset()
    db_path: str = "data/sorupilot.sqlite3"
    init_data_max_age: int = 86400
    ai_pricing_json: str = "{}"

    @classmethod
    def from_env(cls) -> "Settings":
        missing = [k for k in ("BOT_TOKEN", "WEBAPP_URL", "ENCRYPTION_KEY") if not os.getenv(k)]
        if missing:
            raise ConfigError("Eksik ortam değişkeni: " + ", ".join(missing))
        env = os.getenv
        settings = cls(
            bot_token=os.environ["BOT_TOKEN"],
            webhook_secret=env("WEBHOOK_SECRET", ""),
            webapp_url=os.environ["WEBAPP_URL"].rstrip("/"),
            encryption_key=os.environ["ENCRYPTION_KEY"],
            product_name=env("PRODUCT_NAME", "SoruPilot"),
            bot_username=env("BOT_USERNAME", "").lstrip("@"),
            telegram_mode=env("TELEGRAM_MODE", "webhook").lower(),
            llm_provider=env("LLM_PROVIDER", "groq").lower(),
            groq_api_key=env("GROQ_API_KEY", ""),
            groq_model=env("GROQ_MODEL", "") or "openai/gpt-oss-120b",
            cerebras_api_key=env("CEREBRAS_API_KEY", ""),
            cerebras_model=env("CEREBRAS_MODEL", "") or "gpt-oss-120b",
            llm_api_key=env("LLM_API_KEY", ""),
            llm_model=env("LLM_MODEL", "claude-haiku-5-5"),
            trendyol_base_url=env("TRENDYOL_BASE_URL", "https://apigw.trendyol.com").rstrip("/"),
            integrator_name=env("INTEGRATOR_NAME", "SiyahKare"),
            poll_interval=int(env("POLL_INTERVAL", "120")),
            trial_days=int(env("TRIAL_DAYS", "7")),
            price_text=env("PRICE_TEXT", "Aylık 990 TL"),
            payment_text=env("PAYMENT_TEXT", ""),
            stars_price=int(env("STARS_PRICE", "0") or 0),
            operator_name=env("OPERATOR_NAME", "SiyahKare"),
            contact_email=env("CONTACT_EMAIL", ""),
            support_username=env("SUPPORT_USERNAME", "SiyahKare").lstrip("@"),
            admin_ids=frozenset(int(x) for x in env("ADMIN_IDS", "").replace(" ", "").split(",") if x),
            ai_pricing_json=env("AI_PRICING_JSON", "{}"),
            db_path=env("DB_PATH", "data/sorupilot.sqlite3"),
        )
        settings.check()
        return settings

    def check(self) -> None:
        if self.telegram_mode not in ("webhook", "polling"):
            raise ConfigError("TELEGRAM_MODE webhook ya da polling olmalı")
        if self.telegram_mode == "webhook" and (
                len(self.webhook_secret) < 32 or not re.fullmatch(r"[A-Za-z0-9_-]+", self.webhook_secret)):
            raise ConfigError("WEBHOOK_SECRET en az 32 karakter olmalı (A-Z, a-z, 0-9, _ ve -)")
        if not self.webapp_url.startswith("https://"):
            raise ConfigError("WEBAPP_URL https:// ile başlamalı (Telegram Mini App şartı)")
        if self.llm_provider not in ("groq", "cerebras", "anthropic", "openai", "echo"):
            raise ConfigError("LLM_PROVIDER groq, cerebras, anthropic, openai ya da echo olmalı")
        if self.llm_provider == "groq" and not self.groq_api_key:
            raise ConfigError("GROQ_API_KEY gerekli (ücretsiz: https://console.groq.com/keys)")
        if self.llm_provider == "cerebras" and not self.cerebras_api_key:
            raise ConfigError("CEREBRAS_API_KEY gerekli")
        if self.llm_provider in ("anthropic", "openai") and not self.llm_api_key:
            raise ConfigError("LLM_API_KEY gerekli")
        if not re.fullmatch(r"[A-Za-z0-9]{1,30}", self.integrator_name):
            raise ConfigError("INTEGRATOR_NAME en fazla 30 harf/rakam olmalı (Trendyol User-Agent kuralı)")
        if not 0 <= self.stars_price <= 10000:
            raise ConfigError("STARS_PRICE 0 (kapalı) ile 10000 arasında olmalı")
        if self.poll_interval < 30:
            raise ConfigError("POLL_INTERVAL en az 30 saniye olmalı")
