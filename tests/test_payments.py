import time

import pytest

from tests.conftest import ADMIN, OWNER, init_headers, start_update

H = init_headers()
STARS = {"stars_price": 750}


def hook(env, update):
    r = env.client.post("/telegram/webhook", json=update,
                        headers={"X-Telegram-Bot-Api-Secret-Token": env.settings.webhook_secret})
    assert r.status_code == 200


def connect(env):
    hook(env, start_update())
    r = env.client.post("/api/connect", headers=H, json={"seller_id": "777", "api_key": "K", "api_secret": "S"})
    assert r.status_code == 200, r.text


def pre_checkout(user_id=OWNER, payload=None, amount=750, currency="XTR"):
    return {"update_id": 50, "pre_checkout_query": {
        "id": "pcq1", "from": {"id": user_id}, "currency": currency, "total_amount": amount,
        "invoice_payload": payload or f"sub:{user_id}"}}


def paid(charge="ch_1", user_id=OWNER, until=None, recurring=True, first=True, amount=750):
    payment = {"currency": "XTR", "total_amount": amount, "invoice_payload": f"sub:{user_id}",
               "telegram_payment_charge_id": charge, "provider_payment_charge_id": "",
               "is_recurring": recurring, "is_first_recurring": first}
    if until:
        payment["subscription_expiration_date"] = until
    return {"update_id": 51, "message": {"message_id": 7, "date": int(time.time()), "successful_payment": payment,
            "chat": {"id": user_id, "type": "private"}, "from": {"id": user_id, "first_name": "Ayşe", "is_bot": False}}}


@pytest.mark.parametrize("env", [STARS], indirect=True)
def test_subscribe_creates_monthly_stars_invoice(env):
    connect(env)
    r = env.client.post("/api/subscribe", headers=H)
    assert r.status_code == 200 and r.json()["invoice_link"].startswith("https://t.me/")
    call = env.api.of("createInvoiceLink")[-1]
    assert call["currency"] == "XTR" and call["subscription_period"] == 30 * 86400
    assert call["prices"] == [{"label": "Aylık abonelik", "amount": 750}] and call["payload"] == f"sub:{OWNER}"


def test_subscribe_off_when_no_stars_price(env):
    connect(env)
    assert env.client.post("/api/subscribe", headers=H).status_code == 404


@pytest.mark.parametrize("env", [STARS], indirect=True)
def test_pre_checkout_accepts_own_invoice_and_rejects_others(env):
    connect(env)
    hook(env, pre_checkout())
    assert env.api.of("answerPreCheckoutQuery")[-1]["ok"] is True
    hook(env, pre_checkout(payload="sub:12345"))
    assert env.api.of("answerPreCheckoutQuery")[-1]["ok"] is False
    hook(env, pre_checkout(amount=10))
    rejected = env.api.of("answerPreCheckoutQuery")[-1]
    assert rejected["ok"] is False and "Fiyat" in rejected["error_message"]


@pytest.mark.parametrize("env", [STARS], indirect=True)
def test_payment_activates_subscription_once(env):
    connect(env)
    until = int(time.time()) + 30 * 86400
    hook(env, paid(until=until))
    hook(env, paid(until=until))  # Telegram redelivery must not double count
    me = env.client.get("/api/me", headers=H).json()
    assert me["plan"] == "paid" and me["days_left"] == 30 and me["active"]
    assert len(me["payments"]) == 1 and me["payments"][0]["amount"] == 750
    admin_msgs = [m["text"] for m in env.api.of("sendMessage") if m["chat_id"] == ADMIN]
    assert sum("Yeni abone" in t for t in admin_msgs) == 1


@pytest.mark.parametrize("env", [STARS], indirect=True)
def test_renewal_extends_and_restarts_expired_store(env):
    connect(env)
    now = int(time.time())
    env.store.update_store(OWNER, trial_until=now - 10, paid_until=now - 5, expiry_notified=1)
    env.service.set_active(OWNER, True)
    hook(env, paid("ch_2", until=now + 30 * 86400, first=False))
    row = env.store.store(OWNER)
    assert row["paid_until"] == now + 30 * 86400 and row["expiry_notified"] == 0
    assert any("yenilendi" in m["text"] for m in env.api.of("sendMessage") if m["chat_id"] == OWNER)


@pytest.mark.parametrize("env", [STARS], indirect=True)
def test_admin_refund_and_revenue(env):
    connect(env)
    hook(env, paid(until=int(time.time()) + 30 * 86400))
    hook(env, start_update(ADMIN, "/gelir"))
    assert "750 XTR" in env.api.of("sendMessage")[-1]["text"]
    hook(env, start_update(ADMIN, f"/iade {OWNER} ch_1"))
    assert env.api.of("refundStarPayment")[-1] == {"user_id": OWNER, "telegram_payment_charge_id": "ch_1"}
    assert env.client.get("/api/me", headers=H).json()["plan"] != "paid"
    hook(env, start_update(ADMIN, f"/iade {OWNER} ch_1"))  # second refund refused
    assert len(env.api.of("refundStarPayment")) == 1


def test_non_admin_cannot_refund(env):
    connect(env)
    hook(env, start_update(OWNER, f"/iade {OWNER} ch_1"))
    assert not env.api.of("refundStarPayment")


@pytest.mark.parametrize("env", [STARS], indirect=True)
def test_paysupport_and_abonelik_commands(env):
    hook(env, start_update(OWNER, "/paysupport"))  # works even before /start (Telegram requires it)
    assert "@SiyahKare" in env.api.of("sendMessage")[-1]["text"]
    hook(env, start_update())
    hook(env, start_update(OWNER, "/abonelik"))
    msg = env.api.of("sendMessage")[-1]
    assert "750" in msg["text"] and msg["reply_markup"]["inline_keyboard"][0][0]["url"].startswith("https://t.me/")


@pytest.mark.parametrize("env", [STARS], indirect=True)
def test_expired_message_mentions_stars(env):
    connect(env)
    now = int(time.time())
    env.store.update_store(OWNER, trial_until=now - 10)
    env.client.portal.call(env.service.poll_all)
    assert any("/abonelik" in m["text"] for m in env.api.of("sendMessage") if m["chat_id"] == OWNER)


def test_onboarding_steps(env):
    hook(env, start_update())
    steps = env.client.get("/api/me", headers=H).json()["steps"]
    assert steps == {"chat": True, "connect": False, "rules": False, "try": False, "live": False}
    env.client.post("/api/connect", headers=H, json={"seller_id": "777", "api_key": "K", "api_secret": "S"})
    env.client.put("/api/settings", headers=H, json={"rules": "Kargo 1-2 iş günü. İade 14 gün içinde ücretsiz."})
    env.client.post("/api/try", headers=H, json={"question": "Kalıbı dar mı?"})
    steps = env.client.get("/api/me", headers=H).json()["steps"]
    assert all(steps.values())


def test_old_questions_are_pruned(env):
    connect(env)
    env.ty.add(1)
    env.client.post("/api/check-now", headers=H)
    env.client.post("/api/questions/1/skip", headers=H)
    env.store._run("UPDATE questions SET created_at = ?", (int(time.time()) - 400 * 86400,))
    env.client.portal.call(env.service.poll_all)
    assert env.store.question(OWNER, 1) is None


def test_legal_pages(env):
    for path in ("/gizlilik", "/sartlar"):
        r = env.client.get(path)
        assert r.status_code == 200 and "{{" not in r.text and "SiyahKare" in r.text
