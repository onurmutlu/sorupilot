"""Settings from the environment."""
from __future__ import annotations

import os
import re
from pathlib import Path
from dataclasses import dataclass


PROD_TRENDYOL_URL = "https://apigw.trendyol.com"
STAGE_TRENDYOL_URL = "https://stageapigw.trendyol.com"
PROD_DB_PATH = "data/sorupilot.sqlite3"
STAGE_DB_PATH = "data/stage/sorupilot-stage.sqlite3"


class ConfigError(ValueError):
    pass


def trendyol_target_from_env() -> tuple[str, str]:
    environment = os.getenv("TRENDYOL_ENVIRONMENT", "production").strip().lower()
    default_url = STAGE_TRENDYOL_URL if environment == "stage" else PROD_TRENDYOL_URL
    base_url = os.getenv("TRENDYOL_BASE_URL", default_url).rstrip("/")
    _check_trendyol_target(environment, base_url)
    return environment, base_url


def _check_trendyol_target(environment: str, base_url: str) -> None:
    if environment not in ("production", "stage"):
        raise ConfigError("TRENDYOL_ENVIRONMENT production ya da stage olmalı")
    if environment == "stage" and base_url != STAGE_TRENDYOL_URL:
        raise ConfigError("Stage yalnızca https://stageapigw.trendyol.com kullanabilir")


def stage_question_id_from_env() -> int:
    value = os.getenv("TRENDYOL_STAGE_QUESTION_ID", "").strip()
    if not re.fullmatch(r"[1-9][0-9]{0,18}", value) or int(value) > 2**63 - 1:
        raise ConfigError("TRENDYOL_STAGE_QUESTION_ID pozitif bir test sorusu ID'si olmalı")
    return int(value)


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
    llm_provider: str = "anthropic"           # anthropic | openai | echo (development only)
    llm_api_key: str = ""
    llm_model: str = "claude-haiku-5-5"
    # Trendyol
    trendyol_base_url: str = PROD_TRENDYOL_URL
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
    db_path: str = PROD_DB_PATH
    init_data_max_age: int = 86400
    trendyol_environment: str = "production"
    trendyol_stage_question_id: int | None = None

    @classmethod
    def from_env(cls) -> "Settings":
        missing = [k for k in ("BOT_TOKEN", "WEBAPP_URL", "ENCRYPTION_KEY") if not os.getenv(k)]
        if missing:
            raise ConfigError("Eksik ortam değişkeni: " + ", ".join(missing))
        env = os.getenv
        environment, trendyol_base_url = trendyol_target_from_env()
        stage = environment == "stage"
        settings = cls(
            bot_token=os.environ["BOT_TOKEN"],
            webhook_secret=env("WEBHOOK_SECRET", ""),
            webapp_url=os.environ["WEBAPP_URL"].rstrip("/"),
            encryption_key=os.environ["ENCRYPTION_KEY"],
            product_name=env("PRODUCT_NAME", "SoruPilot"),
            bot_username=env("BOT_USERNAME", "").lstrip("@"),
            telegram_mode=env("TELEGRAM_MODE", "webhook").lower(),
            llm_provider=env("LLM_PROVIDER", "echo" if stage else "anthropic").lower(),
            llm_api_key=env("LLM_API_KEY", ""),
            llm_model=env("LLM_MODEL", "claude-haiku-5-5"),
            trendyol_base_url=trendyol_base_url,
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
            db_path=env("DB_PATH", STAGE_DB_PATH if stage else PROD_DB_PATH),
            trendyol_environment=environment,
            trendyol_stage_question_id=stage_question_id_from_env() if stage else None,
        )
        settings.check()
        return settings

    def check(self) -> None:
        _check_trendyol_target(self.trendyol_environment, self.trendyol_base_url)
        if self.trendyol_environment == "stage":
            if (type(self.trendyol_stage_question_id) is not int
                    or not 0 < self.trendyol_stage_question_id <= 2**63 - 1):
                raise ConfigError("TRENDYOL_STAGE_QUESTION_ID pozitif bir test sorusu ID'si olmalı")
            if self.llm_provider != "echo" or self.stars_price != 0 or self.payment_text.strip():
                raise ConfigError("Stage için LLM_PROVIDER=echo, STARS_PRICE=0 ve boş PAYMENT_TEXT gerekir")
            if (not self.db_path.strip() or
                    Path(self.db_path).resolve() == Path(PROD_DB_PATH).resolve()):
                raise ConfigError("Stage için ayrı bir DB_PATH kullanın")
        if self.telegram_mode not in ("webhook", "polling"):
            raise ConfigError("TELEGRAM_MODE webhook ya da polling olmalı")
        if self.telegram_mode == "webhook" and (
                len(self.webhook_secret) < 32 or not re.fullmatch(r"[A-Za-z0-9_-]+", self.webhook_secret)):
            raise ConfigError("WEBHOOK_SECRET en az 32 karakter olmalı (A-Z, a-z, 0-9, _ ve -)")
        if not self.webapp_url.startswith("https://"):
            raise ConfigError("WEBAPP_URL https:// ile başlamalı (Telegram Mini App şartı)")
        if self.llm_provider not in ("anthropic", "openai", "echo"):
            raise ConfigError("LLM_PROVIDER anthropic, openai ya da echo olmalı")
        if self.llm_provider != "echo" and not self.llm_api_key:
            raise ConfigError("LLM_API_KEY gerekli")
        if not re.fullmatch(r"[A-Za-z0-9]{1,30}", self.integrator_name):
            raise ConfigError("INTEGRATOR_NAME en fazla 30 harf/rakam olmalı (Trendyol User-Agent kuralı)")
        if not 0 <= self.stars_price <= 10000:
            raise ConfigError("STARS_PRICE 0 (kapalı) ile 10000 arasında olmalı")
        if self.poll_interval < 30:
            raise ConfigError("POLL_INTERVAL en az 30 saniye olmalı")
