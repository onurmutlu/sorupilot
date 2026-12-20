"""Redacted local configuration checks. Does not open connections or files."""
import importlib.util
import os
import re


def readiness(env=None):
    env=os.environ if env is None else env
    def present(key):
        return bool(env.get(key,"").strip())
    seller=env.get("LEAD_TRENDYOL_SELLER_ID","")
    sid=bool(re.fullmatch(r"[0-9]{1,20}",seller)) and int(seller)>0
    integ=bool(re.fullmatch(r"[A-Za-z0-9]{1,30}",env.get("LEAD_TRENDYOL_INTEGRATOR","SiyahKare")))
    admin=env.get("LEAD_ADMIN_ID","")
    admin_valid=bool(re.fullmatch(r"[0-9]{1,20}",admin)) and int(admin)>0
    token=env.get("LEAD_BOT_TOKEN","")
    telegram=bool(token.strip()) and token!=env.get("BOT_TOKEN")
    provider=env.get("LEAD_LLM_PROVIDER","anthropic")
    audit={"seller_id_format":sid,"api_key_present":present("LEAD_TRENDYOL_API_KEY"),
           "api_secret_present":present("LEAD_TRENDYOL_API_SECRET"),"integrator_format":integ}
    ai={"provider_supported":provider in ("anthropic","openai"),
        "api_key_present":present("LEAD_LLM_API_KEY"),"model_present":present("LEAD_LLM_MODEL")}
    bot={"separate_token_present":telegram,"admin_id_format":admin_valid}
    httpx_available=importlib.util.find_spec("httpx") is not None
    return {"network_calls":0,"checks_only":True,"httpx_installed":httpx_available,
            "seller_audit":{"configured":all(audit.values()) and httpx_available,"checks":audit},
            "ai":{"configured":all(ai.values()) and httpx_available,"checks":ai},
            "telegram":{"configured":all(bot.values()) and httpx_available,"checks":bot},
            "authenticated":False,"authorization_verified":False,
            "local_demo":"available"}
