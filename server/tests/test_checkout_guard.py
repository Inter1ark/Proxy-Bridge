"""Checkout guard: placeholder email domains are rejected, and one address cannot open invoices without limit."""
from app.config import settings
from app.routers.checkout import _recent, is_valid_email


def test_fake_domains_rejected():
    assert not is_valid_email("user@example.com")
    assert not is_valid_email("new@example.org")
    assert is_valid_email("someone@gmail.com")


def test_checkout_rate_limit(client):
    old = settings.CHECKOUT_RATE_LIMIT
    settings.CHECKOUT_RATE_LIMIT = 2
    _recent.clear()
    try:
        body = {"plan_id": "month", "method": "cryptobot", "email": "buyer@gmail.com"}
        codes = [client.post("/api/checkout", json=body).status_code for _ in range(3)]
        assert codes[:2] != [429, 429]
        assert codes[2] == 429
    finally:
        settings.CHECKOUT_RATE_LIMIT = old
        _recent.clear()
