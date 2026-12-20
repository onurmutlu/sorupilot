import pytest

from app.config import STAGE_TRENDYOL_URL
from tests.conftest import OWNER, callback
from tests.test_flow import H, check, connect, hook

pytestmark = pytest.mark.parametrize("env", [{
    "trendyol_environment": "stage",
    "trendyol_base_url": STAGE_TRENDYOL_URL,
    "payment_text": "",
}], indirect=True)


def test_stage_settings_reject_automatic_mode_and_allow_saving_rules(env):
    assert connect(env)["approval_required"] is True
    r = env.client.put("/api/settings", headers=H, json={"mode": "auto"})
    assert r.status_code == 400
    assert "satıcı onayı" in r.json()["detail"]
    r = env.client.put("/api/settings", headers=H, json={"mode": "approve", "rules": "Kargo iki iş günü."})
    assert r.status_code == 200
    assert r.json()["mode"] == "approve" and r.json()["rules"] == "Kargo iki iş günü."


def test_stage_legacy_auto_setting_waits_for_owner_and_publication(env):
    connect(env)
    env.store.update_settings(OWNER, {"mode": "auto"})
    assert env.client.get("/api/me", headers=H).json()["mode"] == "approve"
    assert env.store.store(OWNER)["mode"] == "auto"
    env.ty.add(1301)
    answer = "Merhaba, ürün standart kalıptır ve kendi numaranızı alabilirsiniz."
    env.llm.say(answer, confident=True)
    assert check(env)["new_questions"] == 1
    assert env.store.question(OWNER, 1301)["status"] == "pending"
    assert env.ty.answers == []
    hook(env, callback("ok:1301", user_id=12345))
    assert env.ty.answers == []
    hook(env, callback("ok:1301"))
    assert env.ty.answers == [(1301, answer)]
    assert env.store.question(OWNER, 1301)["status"] == "submitted"
    env.ty.publications[1301] = ("ANSWERED", "10001", "")
    assert check(env)["week"]["answered"] == 1
    assert check(env)["week"]["auto"] == 0
