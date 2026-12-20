import time

from app.trendyol import TrendyolError
from tests.conftest import OWNER, ADMIN, auth_error, callback, init_headers, start_update

H = init_headers()


def hook(env, update):
    r = env.client.post("/telegram/webhook", json=update,
                        headers={"X-Telegram-Bot-Api-Secret-Token": env.settings.webhook_secret})
    assert r.status_code == 200


def connect(env):
    hook(env, start_update())
    r = env.client.post("/api/connect", headers=H, json={"seller_id": "777", "api_key": "KEY", "api_secret": "SECRET"})
    assert r.status_code == 200, r.text
    return r.json()


def check(env):
    r = env.client.post("/api/check-now", headers=H)
    assert r.status_code == 200, r.text
    return r.json()


def test_webhook_rejects_wrong_secret(env):
    r = env.client.post("/telegram/webhook", json=start_update(), headers={"X-Telegram-Bot-Api-Secret-Token": "x"})
    assert r.status_code == 403


def test_start_creates_store_and_tells_admin(env):
    hook(env, start_update())
    assert env.store.store(OWNER)["chat_ready"] == 1
    sent = env.api.of("sendMessage")
    assert any(m["chat_id"] == ADMIN for m in sent)
    assert any("web_app" in str(m.get("reply_markup")) for m in sent if m["chat_id"] == OWNER)


def test_connect_encrypts_keys_and_starts_trial(env):
    view = connect(env)
    assert view["connected"] and view["active"] and view["plan"] == "trial" and view["days_left"] == 7
    row = env.store.store(OWNER)
    assert "KEY" not in row["api_key_enc"] and "SECRET" not in row["api_secret_enc"]
    assert env.service.vault.open(row["api_secret_enc"]) == "SECRET"
    assert "api_key" not in str(env.client.get("/api/me", headers=H).json()).lower()


def test_connect_with_bad_keys_fails_cleanly(env):
    env.ty.fail_with = auth_error()
    r = env.client.post("/api/connect", headers=H, json={"seller_id": "777", "api_key": "K", "api_secret": "S"})
    assert r.status_code == 400 and "reddedildi" in r.json()["detail"]
    assert not env.store.store(OWNER)["seller_id"]


def test_seller_id_must_be_digits(env):
    r = env.client.post("/api/connect", headers=H, json={"seller_id": "abc", "api_key": "K", "api_secret": "S"})
    assert r.status_code == 400


def test_new_question_goes_to_telegram_for_approval(env):
    connect(env)
    env.ty.products["AYK-1"] = {"title": "Spor Ayakkabı", "brand": "X", "category": "Ayakkabı",
                                "description": "Standart kalıp", "attributes": ["Materyal: Deri"],
                                "variants": [{"label": "42", "in_stock": True, "price": 999, "on_sale": True}]}
    env.ty.add(1001)
    assert check(env)["new_questions"] == 1
    q = env.store.question(OWNER, 1001)
    assert q["status"] == "pending" and q["draft"] and q["tg_message_id"]
    prompt = env.llm.prompts[-1][1][0]["content"]
    assert "Materyal: Deri" in prompt and "42 (stokta)" in prompt and "Kalıbı dar mı?" in prompt
    msg = [m for m in env.api.of("sendMessage") if "Yeni soru" in m["text"]][-1]
    datas = [b["callback_data"] for b in msg["reply_markup"]["inline_keyboard"][0]]
    assert datas == ["ok:1001", "ed:1001", "sk:1001"]
    assert env.ty.answers == []  # nothing published without approval
    # the same question is not drafted twice
    assert check(env)["new_questions"] == 0


def test_approve_button_submits_then_confirms_publication(env):
    connect(env)
    env.ty.add(1001)
    env.llm.say("Merhaba, ürünümüz standart kalıptır, 42 alabilirsiniz.")
    check(env)
    hook(env, callback("ok:1001"))
    assert env.ty.answers == [(1001, "Merhaba, ürünümüz standart kalıptır, 42 alabilirsiniz.")]
    assert env.store.question(OWNER, 1001)["status"] == "submitted"
    assert "Yayın onayı bekleniyor" in env.api.of("editMessageText")[-1]["text"]
    assert check(env)["week"]["answered"] == 0
    env.ty.publications[1001] = ("ANSWERED", "10001", "")
    assert check(env)["week"]["answered"] == 1
    assert env.store.question(OWNER, 1001)["status"] == "answered"
    assert "yayınlandı" in env.api.of("editMessageText")[-1]["text"]
    # pressing again does not post twice
    hook(env, callback("ok:1001"))
    assert len(env.ty.answers) == 1


def test_other_user_cannot_approve(env):
    connect(env)
    env.ty.add(1001)
    check(env)
    hook(env, callback("ok:1001", user_id=12345))
    assert env.ty.answers == []


def test_edit_flow_sends_owner_text(env):
    connect(env)
    env.ty.add(1001)
    check(env)
    hook(env, callback("ed:1001"))
    hook(env, start_update(text="kısa"))  # too short → asks again
    assert env.ty.answers == []
    hook(env, start_update(text="Merhaba, kalıbı biraz dardır, bir büyük numara öneririz."))
    assert env.ty.answers == [(1001, "Merhaba, kalıbı biraz dardır, bir büyük numara öneririz.")]
    assert env.store.question(OWNER, 1001)["final_answer"].startswith("Merhaba, kalıbı")


def test_skip(env):
    connect(env)
    env.ty.add(1001)
    check(env)
    hook(env, callback("sk:1001"))
    assert env.store.question(OWNER, 1001)["status"] == "skipped" and env.ty.answers == []


def test_auto_mode_sends_confident_and_holds_unsure(env):
    env.ty.products["AYK-1"] = {"title": "Spor Ayakkabı", "description": "Standart kalıp"}
    connect(env)
    env.client.put("/api/settings", headers=H, json={"mode": "auto", "rules": "Kargo 1-2 iş günü."})
    env.ty.add(1, "Kargo ne zaman çıkar?")
    env.ty.add(2, "Ürün kırık geldi, iade istiyorum")
    env.llm.say("Merhaba, siparişleriniz 1-2 iş günü içinde kargoya verilir.", confident=True)
    env.llm.say("Yaşadığınız sorun için üzgünüz, hemen ilgileneceğiz.", confident=False, note="İade talebi")
    check(env)
    assert env.ty.answers == [(1, "Merhaba, siparişleriniz 1-2 iş günü içinde kargoya verilir.")]
    assert env.store.question(OWNER, 1)["status"] == "submitted_auto"
    assert env.store.question(OWNER, 2)["status"] == "pending"
    env.ty.publications[1] = ("ANSWERED", "10001", "")
    assert check(env)["week"]["auto"] == 1
    assert env.store.question(OWNER, 1)["status"] == "auto_answered"


def test_policy_filter_blocks_phone_and_links(env):
    connect(env)
    env.client.put("/api/settings", headers=H, json={"mode": "auto"})
    env.ty.add(1)
    env.llm.say("Detaylı bilgi için 0532 123 45 67 numaralı WhatsApp hattımızdan yazın.", confident=True)
    check(env)
    q = env.store.question(OWNER, 1)
    assert q["status"] == "pending" and "telefon" in q["note"]
    assert env.ty.answers == []
    r = env.client.post("/api/questions/1/send", headers=H, json={})
    assert r.status_code == 400


def test_llm_down_still_asks_seller(env):
    connect(env)
    env.llm.error = True
    env.ty.add(1)
    check(env)
    q = env.store.question(OWNER, 1)
    assert q["status"] == "pending" and q["draft"] == "" and "elle" in q["note"]
    msg = [m for m in env.api.of("sendMessage") if "Yeni soru" in m["text"]][-1]
    assert [b["callback_data"] for b in msg["reply_markup"]["inline_keyboard"][0]] == ["ed:1", "sk:1"]


def test_rejected_keys_pause_store_and_notify(env):
    connect(env)
    env.ty.fail_with = auth_error()
    check(env)
    row = env.store.store(OWNER)
    assert row["active"] == 0 and "reddedildi" in row["last_error"]
    assert any("yeniden bağla" in m["text"] for m in env.api.of("sendMessage"))


def test_failed_answer_keeps_question_answerable_on_network_error(env):
    connect(env)
    env.ty.add(1)
    check(env)
    env.ty.answer_fail = TrendyolError(None, "Trendyol'a ulaşılamadı")
    r = env.client.post("/api/questions/1/send", headers=H, json={})
    assert r.status_code == 502
    assert env.store.question(OWNER, 1)["status"] == "pending"
    env.ty.answer_fail = None
    assert env.client.post("/api/questions/1/send", headers=H, json={}).status_code == 200


def test_panel_send_with_edited_text(env):
    connect(env)
    env.ty.add(1)
    check(env)
    r = env.client.post("/api/questions/1/send", headers=H, json={"text": "Merhaba, evet stokta mevcuttur."})
    assert r.status_code == 200 and r.json()["status"] == "submitted"
    rows = env.client.get("/api/questions", headers=H).json()
    assert rows[0]["final_answer"] == "Merhaba, evet stokta mevcuttur."


def test_trial_expiry_stops_polling_and_admin_extends(env):
    connect(env)
    env.store.update_store(OWNER, trial_until=int(time.time()) - 10)
    env.ty.add(1)
    assert env.client.post("/api/check-now", headers=H).status_code == 402
    hook(env, start_update(user_id=ADMIN, text=f"/uzat {OWNER} 30"))
    view = env.client.get("/api/me", headers=H).json()
    assert view["plan"] == "paid" and view["days_left"] == 30
    assert check(env)["new_questions"] == 1


def test_try_endpoint(env):
    hook(env, start_update())
    env.llm.say("Merhaba, evet uyumludur.", confident=True)
    r = env.client.post("/api/try", headers=H, json={"question": "iPhone 15 ile uyumlu mu?"})
    assert r.status_code == 200 and r.json()["answer"] == "Merhaba, evet uyumludur."


def test_unauthenticated_api_is_rejected(env):
    assert env.client.get("/api/me").status_code == 401
    assert env.client.post("/api/questions/1/send", json={}).status_code == 401


def test_pages_served(env):
    assert "SoruPilot" in env.client.get("/").text
    assert "app.js" in env.client.get("/app").text


def test_rejected_answer_needs_edit_and_is_never_resubmitted_automatically(env):
    env.ty.products["AYK-1"] = {"title": "Spor Ayakkabı", "description": "Standart kalıp"}
    connect(env)
    env.client.put("/api/settings", headers=H, json={"mode": "auto"})
    env.ty.add(1)
    check(env)
    assert env.store.question(OWNER, 1)["status"] == "submitted_auto"
    # A previous rejection or a plain waiting status is not proof that this reply failed.
    env.ty.publications[1] = ("WAITING_FOR_ANSWER", "", "9999")
    check(env)
    assert env.store.question(OWNER, 1)["status"] == "submitted_auto"
    env.ty.publications[1] = ("WAITING_FOR_ANSWER", "", "10001")
    check(env)
    q = env.client.get("/api/questions", headers=H).json()[0]
    assert q["status"] == "pending" and q["revision_required"] and "reddetti" in q["note"]
    update = env.api.of("editMessageText")[-1]
    assert [b["callback_data"] for b in update["reply_markup"]["inline_keyboard"][0]] == ["ed:1", "sk:1"]
    hook(env, callback("ok:1"))  # stale approval must not repeat the rejected text
    check(env)
    assert len(env.ty.answers) == 1
    hook(env, callback("ed:1"))
    hook(env, start_update(text="Merhaba, ölçü tablosundaki değerlere göre seçim yapabilirsiniz."))
    assert len(env.ty.answers) == 2
    assert env.store.question(OWNER, 1)["status"] == "submitted"
    env.ty.publications[1] = ("ANSWERED", "10002", "10001")
    assert check(env)["week"]["answered"] == 1


def test_other_answer_is_not_attributed_to_sorupilot(env):
    connect(env)
    env.ty.add(1)
    check(env)
    hook(env, callback("ok:1"))
    env.ty.publications[1] = ("ANSWERED", "90000", "")
    assert check(env)["week"]["answered"] == 0
    row = env.client.get("/api/questions", headers=H).json()[0]
    assert row["status"] == "unverified" and not row["publication_confirmed"]
    assert len(env.ty.answers) == 1


def test_followup_failure_keeps_submission_pending(env):
    connect(env)
    env.ty.add(1)
    check(env)
    hook(env, callback("ok:1"))
    env.ty.publication_failure = TrendyolError(503, "temporary")
    assert check(env)["week"]["submitted"] == 1
    env.ty.publication_failure = None
    env.ty.publications[1] = ("ANSWERED", "10001", "")
    assert check(env)["week"]["answered"] == 1
    assert len(env.ty.answers) == 1


def test_old_answers_without_publication_evidence_stay_in_history(env):
    connect(env)
    env.ty.add(1)
    check(env)
    env.store.update_question(OWNER, 1, status="answered", final_answer="Eski kayıt.")
    assert check(env)["week"]["answered"] == 0
    row = env.client.get("/api/questions", headers=H).json()[0]
    assert row["status"] == "answered" and not row["publication_confirmed"]


def test_publication_checks_do_not_cross_seller_reconnect(env):
    connect(env)
    env.ty.add(1)
    check(env)
    hook(env, callback("ok:1"))
    env.store.update_store(OWNER, seller_id="888")
    env.ty.publications[1] = ("ANSWERED", "10001", "")
    assert check(env)["week"]["submitted"] == 1
    assert env.ty.status_checks == []
