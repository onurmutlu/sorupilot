import pytest

from app.config import STAGE_TRENDYOL_URL
from tests.conftest import OWNER, callback
from tests.test_flow import H, check, connect, hook

pytestmark = pytest.mark.parametrize("env", [{
    "trendyol_environment": "stage",
    "trendyol_base_url": STAGE_TRENDYOL_URL,
    "payment_text": "",
    "trendyol_stage_question_id": 1301,
}], indirect=True)


def test_stage_settings_reject_automatic_mode_and_allow_saving_rules(env):
    env.ty.add(1301)
    assert connect(env)["approval_required"] is True
    r = env.client.put("/api/settings", headers=H, json={"mode": "auto"})
    assert r.status_code == 400
    assert "satıcı onayı" in r.json()["detail"]
    r = env.client.put("/api/settings", headers=H, json={"mode": "approve", "rules": "Kargo iki iş günü."})
    assert r.status_code == 200
    assert r.json()["mode"] == "approve" and r.json()["rules"] == "Kargo iki iş günü."


def test_stage_legacy_auto_setting_waits_for_owner_and_publication(env):
    env.ty.add(1301)
    connect(env)
    env.store.update_settings(OWNER, {"mode": "auto"})
    assert env.client.get("/api/me", headers=H).json()["mode"] == "approve"
    assert env.store.store(OWNER)["mode"] == "auto"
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


def test_stage_does_not_list_or_touch_other_questions(env, monkeypatch):
    async def no_bulk(*args, **kwargs):
        pytest.fail("Bulk Trendyol Q&A access is not allowed in stage")

    monkeypatch.setattr(env.ty, "waiting_questions", no_bulk)
    monkeypatch.setattr(env.ty, "questions_between", no_bulk)
    env.ty.add(1302, "Başka testçinin sorusu")
    env.ty.add(1301, "Pilot sorusu")
    connect(env)
    other = env.ty.questions[0]
    env.store.add_question(OWNER, other, "Başka bir sorunun taslak cevabı.", True, "", "pending")
    assert check(env)["new_questions"] == 1
    assert [row["id"] for row in env.client.get("/api/questions", headers=H).json()] == [1301]
    assert env.client.post("/api/report", headers=H).status_code == 403
    for action in ("send", "skip"):
        response = env.client.post(f"/api/questions/1302/{action}", headers=H, json={})
        assert response.status_code == 404
    for action in ("ok", "ed", "sk"):
        hook(env, callback(f"{action}:1302"))
    assert not env.store.has_edit(OWNER) and env.ty.answers == []
    env.store.update_question(OWNER, 1302, status="submitted", submission_seller_id="777",
                              trendyol_answer_id="4321")
    hook(env, callback("ok:1301"))
    assert [qid for qid, _ in env.ty.answers] == [1301]
    env.ty.publications[1301] = ("ANSWERED", "10001", "")
    assert check(env)["week"]["answered"] == 1
    assert env.ty.detail_calls == [1301, 1301]
    assert env.ty.status_checks == [1301]
