"""The Telegram sales bot: one live message, key purchase, account, store drafts, articles and the delivery hooks."""

import json
import re

import pytest

from app.config import settings
from app.models import License, Order, StoreOrder, StoreProxy, TgUser, to_db, utcnow
from app.tgbot import articles, bot, hooks

CHAT = 777


@pytest.fixture(autouse=True)
def bot_settings(monkeypatch):
    monkeypatch.setattr(settings, "STARS_BOT_TOKEN", "")  # no outgoing calls
    monkeypatch.setattr(settings, "STARS_BOT_USERNAME", "pb_test_bot")
    monkeypatch.setattr(settings, "STARS_RUB_RATE", 1.0)


def user(lang="ru"):
    return {"id": CHAT, "is_bot": False, "first_name": "Ann", "username": "ann", "language_code": lang}


def message(text, lang="ru"):
    return {"update_id": 1, "message": {"message_id": 1, "from": user(lang), "text": text,
                                         "chat": {"id": CHAT, "type": "private"}}}


def callback(data, mid=5, pay_url=None):
    m = {"message_id": mid, "chat": {"id": CHAT, "type": "private"}, "photo": [{"file_id": "f"}], "caption": "x"}
    if pay_url:
        m["reply_markup"] = {"inline_keyboard": [[{"text": "pay", "url": pay_url}]]}
    return {"update_id": 2, "callback_query": {"id": "cq1", "from": user(), "data": data, "message": m}}


def texts(calls):
    out = []
    for c in calls:
        out.append(c.get("text") or c.get("caption") or (c.get("media") or {}).get("caption") or "")
    return "\n".join(out)


def buttons(calls):
    out = []
    for c in calls:
        for row in (c.get("reply_markup") or {}).get("inline_keyboard", []):
            out.extend(row)
    return out


def live(calls):
    """The call that draws the live message (a new photo or an edit of the pressed one)."""
    return [c for c in calls if c["method"] in ("sendPhoto", "editMessageMedia")]


def test_start_creates_user_and_records_source(db_session):
    calls = bot.handle_update(db_session, message("/start ads_test1"))
    assert calls[0]["method"] == "sendPhoto" and calls[0]["photo"] == "@media:welcome"
    assert "Proxifier" in calls[0]["caption"]
    u = db_session.get(TgUser, CHAT)
    assert u.cabinet.startswith("W-") and len(u.cabinet) == 32 and u.source == "ads_test1" and u.lang == "ru"
    bot.handle_update(db_session, message("/start ads_other"))
    db_session.refresh(u)
    assert u.source == "ads_test1"


def test_one_live_message(db_session):
    bot.handle_update(db_session, message("/start"))
    # a button press edits the pressed message in place
    calls = bot.handle_update(db_session, callback("m:plans", mid=42))
    assert [c["method"] for c in calls] == ["answerCallbackQuery", "editMessageMedia"]
    assert calls[1]["message_id"] == 42 and calls[1]["media"]["media"] == "@media:plans"
    # the poller remembers the live message; a typed command then edits it instead of sending a new one
    bot.remember_live_message(db_session, calls, [{"ok": True}, {"ok": True, "result": {"message_id": 42}}])
    assert bot.state(db_session.get(TgUser, CHAT))["mid"] == 42
    calls = bot.handle_update(db_session, message("/help"))
    assert calls[0]["method"] == "editMessageMedia" and calls[0]["message_id"] == 42
    # a press on an old text-only message replaces it with a photo
    old = {"update_id": 2, "callback_query": {"id": "c", "from": user(), "data": "m:home",
                                               "message": {"message_id": 7, "chat": {"id": CHAT, "type": "private"}, "text": "old"}}}
    calls = bot.handle_update(db_session, old)
    assert [c["method"] for c in calls] == ["answerCallbackQuery", "deleteMessage", "deleteMessage", "sendPhoto"]
    assert {c.get("message_id") for c in calls[1:3]} == {7, 42}


def test_language_switch(db_session):
    bot.handle_update(db_session, message("/start", lang="en"))
    assert db_session.get(TgUser, CHAT).lang == "en"
    calls = bot.handle_update(db_session, callback("m:lang"))
    assert db_session.get(TgUser, CHAT).lang == "ru"
    assert "Proxifier" in texts(calls) and "программа" in texts(calls)


def test_buy_key_with_yookassa(db_session, mock_yookassa):
    bot.handle_update(db_session, message("/start"))
    calls = bot.handle_update(db_session, callback("m:plans"))
    assert any(b.get("callback_data") == "p:month" for b in buttons(calls))
    calls = bot.handle_update(db_session, callback("p:month"))
    assert any(b.get("callback_data") == "pd:month:3" for b in buttons(calls))
    calls = bot.handle_update(db_session, callback("pd:month:3"))
    assert "148" in texts(calls)
    calls = bot.handle_update(db_session, callback("pm:month:3:y"))
    assert "email" in texts(calls).lower()
    calls = bot.handle_update(db_session, message("buyer@example.com"))
    pay = [b for b in buttons(calls) if b.get("url")]
    assert pay and pay[0]["url"].startswith("https://yookassa.test/pay/")
    order = db_session.query(Order).one()
    assert order.tg_chat_id == CHAT and order.devices == 3 and order.amount_rub == 148 and order.email == "buyer@example.com"
    assert db_session.get(TgUser, CHAT).email == "buyer@example.com"

    # not paid yet: the payment screen stays, with a note and the same pay link
    calls = bot.handle_update(db_session, callback(f"chk:{order.token}", pay_url=pay[0]["url"]))
    assert "не поступила" in texts(calls) and any(b.get("url") == pay[0]["url"] for b in buttons(calls))
    # the provider says paid: the check issues the key, the hook messages the chat
    mock_yookassa["payments"][order.provider_payment_id].update(status="succeeded", paid=True)
    sent = []
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(hooks.api, "enabled", lambda: True)
        mp.setattr(hooks.api, "send_later", lambda calls: sent.append(calls))
        calls = bot.handle_update(db_session, callback(f"chk:{order.token}"))
    db_session.refresh(order)
    assert order.status == "paid" and order.key
    assert "получена" in texts(calls)
    assert sent and order.key in sent[0][0]["text"] and "3 устройствах" in sent[0][0]["text"]
    assert db_session.query(License).filter_by(key=order.key).one().max_devices() == 3


def test_stars_purchase_from_menu(db_session):
    bot.handle_update(db_session, message("/start"))
    bot.handle_update(db_session, callback("pm:lifetime:2:s"))
    calls = bot.handle_update(db_session, callback("em:skip"))
    inv = [c for c in calls if c["method"] == "sendInvoice"]
    assert inv and inv[0]["currency"] == "XTR" and inv[0]["prices"][0]["amount"] == 1000
    assert live(calls) and "⭐" in texts(live(calls))
    order = db_session.query(Order).one()
    assert order.method == "stars" and order.tg_chat_id == CHAT and order.email == ""


def test_link_key_and_renew(db_session, issue_key):
    key = issue_key("month")
    bot.handle_update(db_session, message("/start"))
    calls = bot.handle_update(db_session, message(key.lower()))
    assert "Привязан ключ" in texts(calls)
    u = db_session.get(TgUser, CHAT)
    assert u.license_key == key
    calls = bot.handle_update(db_session, callback("me:keys"))
    assert key in texts(calls)
    lic = db_session.query(License).filter_by(key=key).one()
    assert any(b.get("callback_data") == f"kc:{lic.id}" for b in buttons(calls))
    calls = bot.handle_update(db_session, callback(f"kc:{lic.id}"))
    assert any(b.get("callback_data") == f"rn:{lic.id}" for b in buttons(calls))
    calls = bot.handle_update(db_session, callback(f"rn:{lic.id}"))
    assert any(b.get("callback_data") == f"rp:{lic.id}:3months" for b in buttons(calls))
    calls = bot.handle_update(db_session, callback(f"rm:{lic.id}:3months:s"))
    inv = [c for c in calls if c["method"] == "sendInvoice"]
    assert inv and inv[0]["prices"][0]["amount"] == 375
    order = db_session.query(Order).one()
    assert order.renew_key == key and order.tg_chat_id == CHAT

    calls = bot.handle_update(db_session, callback(f"ad:{lic.id}"))
    assert any(b.get("callback_data") == f"an:{lic.id}:2" for b in buttons(calls))
    calls = bot.handle_update(db_session, callback(f"am:{lic.id}:2:y"))
    assert "Платёжный" in texts(calls)  # YooKassa is not mocked here: a clean error, no crash


def test_other_users_key_is_not_renewable(db_session, issue_key):
    key = issue_key("month")
    lic = db_session.query(License).filter_by(key=key).one()
    bot.handle_update(db_session, message("/start"))
    calls = bot.handle_update(db_session, callback(f"rn:{lic.id}"))
    assert "Ключей пока нет" in texts(calls)


FAKE_CATALOG = {
    "methods": ["yookassa", "cryptobot"],
    "dc": {"price_rub": 400, "days": 30, "countries": [{"code": "US", "ru": "США", "en": "USA"},
                                                       {"code": "DE", "ru": "Германия", "en": "Germany"}]},
    "isp": {"price_rub_month": 850, "terms": [{"months": 1, "days": 30, "price_rub": 850, "price_rub_month": 850, "countries": ["US"]},
                                              {"months": 12, "days": 365, "price_rub": 7800, "price_rub_month": 650, "countries": ["US"]}],
            "countries": [{"code": "US", "ru": "США", "en": "USA"}]},
    "traffic": {"gb_price_rub": {"mobile": 267.0, "residential": 267.0, "datacenter": 81.0}, "min_gb": 1, "max_gb": 100,
                "ttl_max": 1440, "countries": [{"code": "DE", "ru": "Германия", "en": "Germany", "id": 1}]},
}


@pytest.fixture
def fake_store(monkeypatch, db_session):
    monkeypatch.setattr(bot, "catalog", lambda: FAKE_CATALOG)
    created = []

    def validate(db, lic, product, params):
        if product == "dc":
            return {"country": params["country"]}, 400, 2.5
        if product == "isp":
            return {"country": params["country"], "months": params["months"]}, 850 * params["months"], 5.0
        if product == "traffic":
            return dict(params), 267 * int(params["gb"]), 3.0
        if product == "dc_renew":
            return {"proxy_id": params["proxy_id"]}, 400, 2.5
        return {"proxy_id": params["proxy_id"], "gb": params["gb"]}, 267 * int(params["gb"]), 3.0

    def create_order(db, lic, product, params, method, return_to=None):
        clean, amount, _ = validate(db, lic, product, params)
        order = StoreOrder(token="tok" + str(len(created)) + "x" * 28, license_key=lic.key, product=product,
                           params=json.dumps(clean), amount_rub=amount, method=method, provider_payment_id="yk-s")
        db.add(order)
        db.commit()
        order.pay_url = "https://yookassa.test/pay/s"
        created.append((lic.key, product, clean, method, return_to))
        return order

    monkeypatch.setattr(bot.store, "validate", validate)
    monkeypatch.setattr(bot.store, "create_order", create_order)
    return created


def test_store_screen_lists_country_pools(db_session, fake_store):
    bot.handle_update(db_session, message("/start"))
    calls = bot.handle_update(db_session, callback("m:store"))
    text = texts(calls)
    assert "Стран: 2" in text and "🇺🇸🇩🇪" in text and "Стран: 1" in text and "400" in text
    assert live(calls)[0]["media"]["media"] == "@media:store"


def test_store_dc_purchase_goes_to_cabinet_without_key(db_session, fake_store):
    bot.handle_update(db_session, message("/start"))
    calls = bot.handle_update(db_session, callback("s:dc"))
    assert any(b.get("callback_data") == "sc:dc:US" for b in buttons(calls)) and "всего 2" in texts(calls)
    calls = bot.handle_update(db_session, callback("sc:dc:US"))
    assert "400" in texts(calls) and any(b.get("callback_data") == "sm:y" for b in buttons(calls))
    calls = bot.handle_update(db_session, callback("sm:y"))
    assert any(b.get("url") == "https://yookassa.test/pay/s" for b in buttons(calls))
    assert [c["method"] for c in calls] == ["answerCallbackQuery", "editMessageMedia"]
    key, product, clean, method, return_to = fake_store[0]
    u = db_session.get(TgUser, CHAT)
    assert key == u.cabinet and product == "dc" and clean == {"country": "US"} and method == "yookassa"
    assert return_to.startswith("https://t.me/pb_test_bot?start=s_")
    assert db_session.query(StoreOrder).one().tg_chat_id == CHAT


def test_store_traffic_draft_and_linked_key(db_session, fake_store, issue_key, client):
    key = issue_key("month")
    client.post("/api/license/activate", json={"key": key, "hwid": "a" * 64})
    bot.handle_update(db_session, message("/start"))
    bot.handle_update(db_session, message(key))
    bot.handle_update(db_session, callback("s:tr"))
    calls = bot.handle_update(db_session, callback("stt:mobile"))
    assert any(b.get("callback_data") == "sc:tr:DE" for b in buttons(calls))
    bot.handle_update(db_session, callback("sc:tr:DE"))
    calls = bot.handle_update(db_session, callback("sr:interval"))
    assert any(b.get("callback_data") == "sl:30" for b in buttons(calls))
    calls = bot.handle_update(db_session, callback("sl:30"))
    assert any(b.get("callback_data") == "sg:5" for b in buttons(calls))
    calls = bot.handle_update(db_session, callback("sg:other"))
    assert "гигабайт" in texts(calls)
    calls = bot.handle_update(db_session, message("7"))
    assert "1869" in texts(calls)
    bot.handle_update(db_session, callback("sm:c"))
    lic_key, product, clean, method, _ = fake_store[0]
    assert lic_key == key and product == "traffic" and method == "cryptobot"
    assert clean["type"] == "mobile" and clean["country"] == "DE" and clean["rotation"] == "interval" and clean["ttl"] == 30 and clean["gb"] == 7


def test_my_proxies_and_hooks(db_session, fake_store, monkeypatch):
    bot.handle_update(db_session, message("/start"))
    u = db_session.get(TgUser, CHAT)
    p = StoreProxy(license_key=u.cabinet, kind="dc", vendor="dedicated", account="acc", status="active", host="1.2.3.4",
                   port=1080, login="u1", password="p1", country_code="US", ptype="datacenter",
                   expires_at=to_db(utcnow()).replace(microsecond=0))
    db_session.add(p)
    db_session.commit()
    calls = bot.handle_update(db_session, callback("me:px"))
    assert any(b.get("callback_data") == f"px:{p.id}" for b in buttons(calls))
    calls = bot.handle_update(db_session, callback(f"px:{p.id}"))
    assert "socks5://u1:p1@1.2.3.4:1080" in texts(calls)

    order = StoreOrder(token="t" * 32, license_key=u.cabinet, product="dc", params='{"country": "US"}', amount_rub=400,
                       method="yookassa", tg_chat_id=CHAT, proxy_id=p.id)
    db_session.add(order)
    db_session.commit()
    sent = []
    monkeypatch.setattr(hooks.api, "enabled", lambda: True)
    monkeypatch.setattr(hooks.api, "send_later", lambda calls: sent.append(calls))
    hooks.store_event(order, "paid")
    hooks.store_event(order, "done", p)
    assert "Создаём прокси" in sent[0][0]["text"]
    assert "1.2.3.4" in sent[1][0]["text"] and u.cabinet in sent[1][0]["text"] and "Прокси готов" in sent[1][0]["text"]
    assert sent[1][0]["chat_id"] == CHAT


def test_stars_updates_still_handled(db_session):
    bot.handle_update(db_session, message("/start"))
    bot.handle_update(db_session, callback("pm:month:2:s"))
    calls = bot.handle_update(db_session, callback("em:skip"))
    token = [c for c in calls if c["method"] == "sendInvoice"][0]["payload"]
    pre = {"update_id": 3, "pre_checkout_query": {"id": "q1", "from": user(), "currency": "XTR", "total_amount": 150,
                                                   "invoice_payload": token}}
    assert bot.handle_update(db_session, pre)[0]["ok"] is True
    paid = {"update_id": 4, "message": {"message_id": 2, "from": user(), "chat": {"id": CHAT, "type": "private"},
                                         "successful_payment": {"currency": "XTR", "total_amount": 150, "invoice_payload": token,
                                                                "telegram_payment_charge_id": "ch-9", "provider_payment_charge_id": ""}}}
    calls = bot.handle_update(db_session, paid)
    order = db_session.query(Order).filter_by(token=token).one()
    assert order.status == "paid" and order.key in calls[0]["text"]
    calls = bot.handle_update(db_session, callback("me:keys"))
    assert order.key in texts(calls)


def test_articles_and_claude_deep_link(db_session):
    calls = bot.handle_update(db_session, message("/start claude"))
    assert calls[0]["method"] == "sendPhoto" and calls[0]["photo"] == "@media:art_rules"
    assert "Claude" in calls[0]["caption"] and "ChatGPT" in calls[0]["caption"]
    assert db_session.get(TgUser, CHAT).source == "claude"
    assert any(b.get("callback_data") == "a:claude:1" for b in buttons(calls))
    calls = bot.handle_update(db_session, callback("a:claude:2"))
    assert any(b.get("callback_data") == "s:isp" for b in buttons(calls))
    assert any(b.get("url", "").endswith("/blog/rezidentskie-proksi-dlya-claude-i-chatgpt/") for b in buttons(calls))
    # the main menu has the button, the help screen lists all articles
    calls = bot.handle_update(db_session, callback("m:home"))
    assert any(b.get("callback_data") == "a:claude:0" for b in buttons(calls))
    calls = bot.handle_update(db_session, callback("a:list"))
    assert len([b for b in buttons(calls) if b.get("callback_data", "").startswith("a:")]) == 5
    calls = bot.handle_update(db_session, message("/start art_vpn"))
    assert "VPN" in calls[-1]["caption"]


def test_article_pages_fit_a_caption():
    for aid, art in articles.ARTICLES.items():
        for lang in ("ru", "en"):
            for i, page in enumerate(art[lang]):
                visible = re.sub(r"<[^>]+>", "", page)
                assert len(visible) <= 1024, (aid, lang, i, len(visible))
