"""xRocket Pay: checkout, polling, the webhook and the USDT conversion."""

import hashlib
import hmac
import json

from app.keys import normalize_key
from app.models import License
from app.providers.xrocket import usdt_amount, verify_signature


def test_usdt_amount_rounds_up_to_a_cent():
    assert usdt_amount(99, 83.0184) == "1.20"      # 1.1925 -> 1.20
    assert usdt_amount(249, 83.0184) == "3.00"     # 2.9994 -> 3.00
    assert usdt_amount(699, 80.0) == "8.74"        # 8.7375 -> 8.74
    assert usdt_amount(80, 80.0) == "1.00"         # exact
    assert usdt_amount(1, 1000.0) == "0.01"        # never below a cent


def test_checkout_xrocket_creates_order(client, mock_xrocket):
    r = client.post("/api/checkout", json={"plan_id": "lifetime", "email": "a@b.co", "method": "xrocket"})
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["pay_url"].startswith("https://t.me/xrocket?start=inv_")
    inv = next(iter(mock_xrocket["invoices"].values()))
    assert inv["clientInvoiceId"] == data["order_token"] and inv["amount_rub"] == 699
    assert client.get(f"/api/order/{data['order_token']}").json()["method"] == "xrocket"


def test_xrocket_check_marks_paid_once(client, mock_xrocket, db_session):
    r = client.post("/api/checkout", json={"plan_id": "3months", "email": "a@b.co", "method": "xrocket"})
    token = r.json()["order_token"]
    assert client.post(f"/api/order/{token}/check").json()["status"] == "pending"

    iid = next(iter(mock_xrocket["invoices"]))
    mock_xrocket["invoices"][iid]["status"] = "paid"
    data = client.post(f"/api/order/{token}/check").json()
    assert data["status"] == "paid" and normalize_key(data["key"]) == data["key"]
    assert client.post(f"/api/order/{token}/check").json()["key"] == data["key"]
    assert db_session.query(License).count() == 1


def test_xrocket_expired_then_paid(client, mock_xrocket, db_session):
    r = client.post("/api/checkout", json={"plan_id": "month", "email": "a@b.co", "method": "xrocket"})
    token = r.json()["order_token"]
    iid = next(iter(mock_xrocket["invoices"]))
    mock_xrocket["invoices"][iid]["status"] = "expired"
    assert client.post(f"/api/order/{token}/check").json()["status"] == "canceled"
    mock_xrocket["invoices"][iid]["status"] = "paid"
    data = client.post(f"/api/order/{token}/check").json()
    assert data["status"] == "paid" and db_session.query(License).count() == 1


def test_xrocket_webhook_rechecks_the_order(client, mock_xrocket):
    r = client.post("/api/checkout", json={"plan_id": "month", "email": "a@b.co", "method": "xrocket"})
    token = r.json()["order_token"]
    iid = next(iter(mock_xrocket["invoices"]))
    # A forged "paid" body changes nothing: the status comes from the API (still active).
    body = {"type": "invoice", "data": {"event": "invoice_status_changed",
                                        "invoice": {"id": iid, "clientInvoiceId": token, "status": "paid"}}}
    assert client.post("/webhook/xrocket", json=body).status_code == 200
    assert client.get(f"/api/order/{token}").json()["status"] == "pending"

    mock_xrocket["invoices"][iid]["status"] = "paid"
    assert client.post("/webhook/xrocket", json=body).status_code == 200
    assert client.get(f"/api/order/{token}").json()["status"] == "paid"

    assert client.post("/webhook/xrocket", json={"data": {"invoice": {"id": "nope"}}}).status_code == 200
    assert client.post("/webhook/xrocket", content=b"not json",
                       headers={"content-type": "application/json"}).status_code == 400


def test_xrocket_webhook_signature(client, mock_xrocket, monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "XROCKET_WEBHOOK_SECRET", "s3cret")
    r = client.post("/api/checkout", json={"plan_id": "month", "email": "a@b.co", "method": "xrocket"})
    token = r.json()["order_token"]
    iid = next(iter(mock_xrocket["invoices"]))
    mock_xrocket["invoices"][iid]["status"] = "paid"
    raw = json.dumps({"data": {"invoice": {"id": iid, "clientInvoiceId": token}}}).encode()
    ts = "1796382624000"
    good = hmac.new(b"s3cret", ts.encode() + b"." + raw, hashlib.sha256).hexdigest()
    assert verify_signature(raw, ts, good) and not verify_signature(raw, ts, "00" + good[2:])

    r = client.post("/webhook/xrocket", content=raw, headers={"content-type": "application/json",
                                                              "Signature-Timestamp": ts, "Signature": "bad"})
    assert r.status_code == 403
    assert client.get(f"/api/order/{token}").json()["status"] == "pending"
    r = client.post("/webhook/xrocket", content=raw, headers={"content-type": "application/json",
                                                              "Signature-Timestamp": ts, "Signature": good})
    assert r.status_code == 200
    assert client.get(f"/api/order/{token}").json()["status"] == "paid"
