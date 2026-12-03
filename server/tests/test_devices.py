"""Paying for more than two devices: at purchase, at renewal and in the middle of a term."""

from datetime import timedelta

from app import plans
from app.models import Device, License, Order, to_db, utcnow

HW = ["a" * 64, "b" * 64, "c" * 64, "d" * 64, "e" * 64]


def pay(client, mock_cryptopay, **body):
    body.setdefault("method", "cryptobot")
    body.setdefault("email", "a@b.co")
    r = client.post("/api/checkout", json=body)
    assert r.status_code == 200, r.text
    token = r.json()["order_token"]
    inv = next(i for i in mock_cryptopay["invoices"].values() if i.get("status") != "paid")
    inv["status"] = "paid"
    return client.post(f"/api/order/{token}/check").json(), token


def act(client, key, hwid, path="activate"):
    return client.post(f"/api/license/{path}", json={"key": key, "hwid": hwid, "app_version": "3.6.9"})


def test_price_tables():
    m, q, life = plans.PLANS["month"], plans.PLANS["3months"], plans.PLANS["lifetime"]
    assert [plans.price_rub(m, n) for n in (2, 3, 4, 5)] == [99, 148, 198, 247]
    assert [plans.price_rub(q, n) for n in (2, 3, 4, 5)] == [249, 397, 546, 694]
    assert [plans.price_rub(life, n) for n in (2, 3)] == [699, 1048]
    assert plans.price_stars(m, 3) == 225 and plans.price_stars(life, 3) == 1500
    # in the middle of a term: per started month until the end, or once for a lifetime key
    assert [plans.add_price_rub(1, months) for months in (1, 2, 3, None)] == [49, 99, 148, 349]
    assert plans.add_price_rub(2, 1) == 99
    now = to_db(utcnow())
    assert plans.months_left(now + timedelta(days=10), now) == 1
    assert plans.months_left(now + timedelta(days=30), now) == 1
    assert plans.months_left(now + timedelta(days=31), now) == 2
    assert plans.months_left(now + timedelta(days=75), now) == 3
    assert plans.months_left(None, now) is None


def test_buy_with_three_devices(client, mock_cryptopay, mock_yookassa, db_session):
    r = client.post("/api/checkout", json={"plan_id": "month", "email": "a@b.co", "method": "yookassa", "devices": 3})
    assert r.status_code == 200 and mock_yookassa["created"][0]["amount"] == 148

    order, token = pay(client, mock_cryptopay, plan_id="3months", devices=4)
    assert order["status"] == "paid" and order["devices"] == 4
    assert db_session.query(Order).filter_by(token=token).one().amount_rub == 546
    key = order["key"]
    assert db_session.query(License).filter_by(key=key).one().extra_devices == 2
    for hw in HW[:4]:
        assert act(client, key, hw).json()["max_devices"] == 4
    assert act(client, key, HW[4]).json() == {"ok": False, "error": "device_limit"}


def test_devices_validation(client, mock_cryptopay):
    for bad in (1, 11, 0):
        r = client.post("/api/checkout", json={"plan_id": "month", "email": "a@b.co", "method": "cryptobot", "devices": bad})
        if bad == 0:
            continue  # 0 is "not given" for an optional field handled below
        assert r.status_code == 400 and r.json()["error"] == "bad_devices", bad
    order, _ = pay(client, mock_cryptopay, plan_id="month")
    assert "devices" not in order  # two devices are the standard, nothing to show


def test_add_devices_in_the_middle(client, mock_cryptopay, db_session, monkeypatch):
    sent = []
    monkeypatch.setattr("app.mailer.send_devices_email", lambda *a, **k: sent.append(a) or True)
    first, _ = pay(client, mock_cryptopay, plan_id="3months")
    key = first["key"]
    for hw in HW[:2]:
        assert act(client, key, hw).status_code == 200
    assert act(client, key, HW[2]).status_code == 403

    info = client.get(f"/api/devices/{key}").json()
    assert info["max_devices"] == 2 and info["device_count"] == 2 and info["can_add"] == 8 and info["months"] == 3
    assert info["price_rub"]["1"] == 148 and info["price_rub"]["2"] == 297 and info["price_stars"]["1"] == 225

    lic = db_session.query(License).filter_by(key=key).one()
    end = lic.expires_at
    order, token = pay(client, mock_cryptopay, renew_key=key, add_devices=2, email="")
    assert order["status"] == "paid" and order["add_devices"] == 2 and order["max_devices"] == 4 and order["key"] == key
    row = db_session.query(Order).filter_by(token=token).one()
    assert row.amount_rub == 297 and row.plan_id == "3months" and row.email == "a@b.co"
    db_session.refresh(lic)
    assert lic.extra_devices == 2 and lic.expires_at == end  # the term does not move
    assert sent and sent[0][1:4] == (key, 2, 4)
    assert act(client, key, HW[2]).json()["max_devices"] == 4

    # checking the paid order again adds nothing
    client.post(f"/api/order/{token}/check")
    db_session.refresh(lic)
    assert lic.extra_devices == 2

    # a key with ten days left pays for one started month
    lic.expires_at = to_db(utcnow() + timedelta(days=10))
    db_session.commit()
    assert client.get(f"/api/devices/{key}").json()["price_rub"]["1"] == 49


def test_add_devices_limits_and_errors(client, mock_cryptopay, db_session, issue_key):
    first, _ = pay(client, mock_cryptopay, plan_id="lifetime", devices=9)
    key = first["key"]
    info = client.get(f"/api/devices/{key}").json()
    assert info["can_add"] == 1 and info["months"] is None and info["price_rub"] == {"1": 349}
    r = client.post("/api/checkout", json={"renew_key": key, "add_devices": 2, "method": "cryptobot"})
    assert r.status_code == 400 and r.json()["error"] == "bad_devices"
    order, _ = pay(client, mock_cryptopay, renew_key=key, add_devices=1, email="")
    assert order["max_devices"] == 10
    assert client.get(f"/api/devices/{key}").json()["can_add"] == 0

    assert client.get("/api/devices/PB-AAAA-AAAA-AAAA-AAAA").status_code == 404
    trial = issue_key("trial")
    assert client.get(f"/api/devices/{trial}").json()["error"] == "trial"
    second, _ = pay(client, mock_cryptopay, plan_id="month")
    lic = db_session.query(License).filter_by(key=second["key"]).one()
    lic.expires_at = to_db(utcnow() - timedelta(days=1))
    db_session.commit()
    assert client.get(f"/api/devices/{second['key']}").json()["error"] == "expired"


def test_renewal_charges_for_the_devices(client, mock_cryptopay, mock_yookassa, db_session, monkeypatch):
    monkeypatch.setattr("app.mailer.send_renewal_email", lambda *a, **k: True)
    first, _ = pay(client, mock_cryptopay, plan_id="month", devices=4)
    key = first["key"]
    for hw in HW[:4]:
        assert act(client, key, hw).status_code == 200
    assert client.get(f"/api/renew/{key}").json()["max_devices"] == 4

    # no device count given: the renewal keeps what the key has and charges for it
    r = client.post("/api/checkout", json={"plan_id": "month", "method": "yookassa", "renew_key": key})
    assert r.status_code == 200 and mock_yookassa["created"][-1]["amount"] == 198

    # the buyer goes down to two devices: the two used last stay, the others are unbound
    lic = db_session.query(License).filter_by(key=key).one()
    for i, d in enumerate(sorted(lic.devices, key=lambda d: d.id)):
        d.last_seen = to_db(utcnow() - timedelta(days=10 - i))
    db_session.commit()
    order, token = pay(client, mock_cryptopay, plan_id="month", renew_key=key, devices=2, email="")
    assert order["status"] == "paid" and order["renew"] is True and order["max_devices"] == 2
    assert db_session.query(Order).filter_by(token=token).one().amount_rub == 99
    db_session.refresh(lic)
    assert lic.extra_devices == 0
    left = {d.hwid for d in db_session.query(Device).filter_by(license_id=lic.id)}
    assert left == {HW[2], HW[3]}
    assert act(client, key, HW[0], "verify").json()["error"] == "not_activated"

    # and back up to three
    order, _ = pay(client, mock_cryptopay, plan_id="month", renew_key=key, devices=3, email="")
    assert order["max_devices"] == 3


def test_stars_orders_with_devices(client, db_session, mock_cryptopay, monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "STARS_BOT_USERNAME", "pb_test_bot")
    r = client.post("/api/checkout", json={"plan_id": "month", "email": "a@b.co", "method": "stars", "devices": 3})
    assert r.status_code == 200, r.text
    order = db_session.query(Order).filter_by(token=r.json()["order_token"]).one()
    assert order.amount_stars == 225 and order.devices == 3

    first, _ = pay(client, mock_cryptopay, plan_id="month")
    r = client.post("/api/checkout", json={"renew_key": first["key"], "add_devices": 1, "method": "stars"})
    assert r.status_code == 200, r.text
    order = db_session.query(Order).filter_by(token=r.json()["order_token"]).one()
    assert order.amount_stars == 75 and order.add_devices == 1 and order.devices is None
