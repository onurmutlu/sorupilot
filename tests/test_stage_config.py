import pytest

from app.config import ConfigError, Settings, PROD_TRENDYOL_URL, STAGE_TRENDYOL_URL, STAGE_DB_PATH
from app.main import create_app


@pytest.fixture
def env_vars(monkeypatch):
    for key in ("TRENDYOL_ENVIRONMENT", "TRENDYOL_BASE_URL", "LLM_PROVIDER", "LLM_API_KEY",
                "STARS_PRICE", "PAYMENT_TEXT", "DB_PATH"):
        monkeypatch.delenv(key, raising=False)
    for key, value in {"BOT_TOKEN": "test-token", "WEBHOOK_SECRET": "x" * 32,
                       "WEBAPP_URL": "https://test.example", "TELEGRAM_MODE": "webhook",
                       "TRENDYOL_STAGE_QUESTION_ID": "1301",
                       "ENCRYPTION_KEY": "not-used-by-config"}.items():
        monkeypatch.setenv(key, value)
    return monkeypatch


def test_stage_defaults_are_isolated(env_vars):
    env_vars.setenv("TRENDYOL_ENVIRONMENT", "stage")
    settings = Settings.from_env()
    assert settings.trendyol_base_url == STAGE_TRENDYOL_URL
    assert settings.db_path == STAGE_DB_PATH
    assert settings.trendyol_stage_question_id == 1301
    assert settings.llm_provider == "echo"
    assert settings.stars_price == 0


def test_production_default_unchanged(env_vars):
    env_vars.setenv("LLM_API_KEY", "test-key")
    settings = Settings.from_env()
    assert settings.trendyol_environment == "production"
    assert settings.trendyol_base_url == PROD_TRENDYOL_URL
    assert settings.llm_provider == "anthropic"


@pytest.mark.parametrize(("key", "value", "error"), [
    ("TRENDYOL_BASE_URL", PROD_TRENDYOL_URL, "Stage yalnızca"),
    ("TRENDYOL_BASE_URL", "https://stageapigw.trendyol.com.example", "Stage yalnızca"),
    ("TRENDYOL_BASE_URL", "http://stageapigw.trendyol.com", "Stage yalnızca"),
    ("LLM_PROVIDER", "openai", "LLM_PROVIDER=echo"),
    ("STARS_PRICE", "100", "STARS_PRICE=0"),
    ("PAYMENT_TEXT", "banka hesabı", "PAYMENT_TEXT"),
    ("DB_PATH", "./data/sorupilot.sqlite3", "ayrı bir DB_PATH"),
    ("TRENDYOL_ENVIRONMENT", "stgae", "TRENDYOL_ENVIRONMENT"),
    ("TRENDYOL_STAGE_QUESTION_ID", "", "TRENDYOL_STAGE_QUESTION_ID"),
    ("TRENDYOL_STAGE_QUESTION_ID", "9223372036854775808", "TRENDYOL_STAGE_QUESTION_ID"),
    ("TRENDYOL_STAGE_QUESTION_ID", "1301,1302", "TRENDYOL_STAGE_QUESTION_ID"),
])
def test_unsafe_or_invalid_env_stops_app(env_vars, key, value, error):
    env_vars.setenv("TRENDYOL_ENVIRONMENT", "stage")
    env_vars.setenv(key, value)
    with pytest.raises(ConfigError, match=error):
        create_app()
