"""xRocket Pay API client (sync, httpx): the current API at pay.api.xrocket.exchange.

The shop prices are in roubles, but xRocket invoices are in crypto only (fiat invoices are
"not implemented" on their side), so an order is billed in USDT at xRocket's own RUB rate,
rounded up to a cent. The site polls POST /api/order/{token}/check (get_invoice) and the
optional webhook /webhook/xrocket only hurries that check up.
"""

import hashlib
import hmac
import logging
import math
import threading
import time

import httpx

from ..config import settings

logger = logging.getLogger(__name__)

API_URL = "https://pay.api.xrocket.exchange/api/v1"
TIMEOUT = 20.0
ASSET = "USDT"
FIAT = "rub"
RATE_TTL = 300  # seconds the RUB rate is reused


class XRocketError(Exception):
    pass


def _headers() -> dict:
    if not settings.XROCKET_API_TOKEN:
        raise XRocketError("xRocket is not configured (XROCKET_API_TOKEN)")
    return {"Authorization": "Bearer " + settings.XROCKET_API_TOKEN, "Accept": "application/json"}


def _request(method: str, path: str, params: dict | None = None, body: dict | None = None):
    try:
        with httpx.Client(timeout=TIMEOUT) as client:
            resp = client.request(method, API_URL + path, headers=_headers(), params=params, json=body)
    except XRocketError:
        raise
    except Exception as exc:
        raise XRocketError(f"request failed: {exc}") from exc
    try:
        data = resp.json()
    except ValueError:
        data = None
    if resp.status_code == 404 and isinstance(data, dict) and data.get("kind") == "not_found":
        return None
    if resp.status_code >= 400:
        detail = (data or {}).get("detail") or (data or {}).get("title") if isinstance(data, dict) else ""
        raise XRocketError(f"{method} {path}: {resp.status_code} {detail}"[:250])
    return data


_rate_cache: dict[str, tuple[float, float]] = {}
_rate_lock = threading.Lock()


def rub_rate() -> float:
    """Roubles per one USDT by xRocket's own rate (cached for RATE_TTL)."""
    now = time.time()
    with _rate_lock:
        hit = _rate_cache.get(ASSET)
        if hit and now - hit[0] < RATE_TTL:
            return hit[1]
    data = _request("GET", "/rates", {"base": FIAT, "assets": ASSET})
    rate = 0.0
    for item in data or []:
        if isinstance(item, dict) and item.get("currency") == ASSET:
            try:
                rate = float(item.get("rate") or 0)
            except (TypeError, ValueError):
                rate = 0.0
    if rate <= 0:
        raise XRocketError("rates: no RUB rate for " + ASSET)
    with _rate_lock:
        _rate_cache[ASSET] = (now, rate)
    return rate


def usdt_amount(amount_rub: int | float, rate: float) -> str:
    """The USDT price of a rouble amount, rounded up to a cent, as the API wants it (a string)."""
    cents = math.ceil(float(amount_rub) / rate * 100 - 1e-9)
    return f"{max(cents, 1) / 100:.2f}"


def create_invoice(amount_rub: int, description: str, payload: str, expires_in: int = 3600,
                   paid_btn_url: str | None = None) -> dict:
    """Bill a rouble amount in USDT. Returns {"invoice_id", "pay_url", "status", "amount_usdt", "rate"}.

    payload is our order token ("store:<token>" for the proxy store); it goes to clientInvoiceId,
    so GET /invoice?clientInvoiceId= finds the invoice without the id as well.
    """
    rate = rub_rate()
    amount = usdt_amount(amount_rub, rate)
    body: dict = {
        "priceCurrency": ASSET,
        "priceAmount": amount,
        "numPayments": 1,
        "clientInvoiceId": payload[:120],
        "description": description[:1000],
        "expiresIn": int(expires_in) * 1000,
    }
    if paid_btn_url and paid_btn_url.startswith("https://"):
        body["url"] = {"successUrl": paid_btn_url}
    if settings.BASE_URL.startswith("https://"):
        body["callback"] = {"callbackUrl": settings.BASE_URL + "/webhook/xrocket", "payload": {"token": payload}}
    result = _request("POST", "/invoices", body=body) or {}
    links = result.get("links") or {}
    pay_url = links.get("webLink") or links.get("telegramBotLink") or ""
    if not result.get("id") or not pay_url:
        raise XRocketError("invoices: response without id or link")
    logger.info("xRocket invoice created id=%s %s %s (rate %.4f for %s RUB)", result["id"], amount, ASSET, rate, amount_rub)
    return {"invoice_id": str(result["id"]), "pay_url": pay_url, "status": result.get("status", "active"),
            "amount_usdt": amount, "rate": rate}


def get_invoice(invoice_id: str) -> dict | None:
    """The invoice dict with a CryptoBot-like "status" (active | paid | expired) and "paid_asset", or None.

    xRocket statuses: active, paid, partially_paid, expired, cancelled; unknown ones count as active.
    """
    result = _request("GET", "/invoice", {"invoiceId": str(invoice_id)})
    if not isinstance(result, dict) or not result.get("id"):
        return None
    inv = dict(result)
    raw = str(result.get("status") or "active")
    inv["raw_status"] = raw
    inv["status"] = "paid" if raw == "paid" else "expired" if raw in ("expired", "cancelled") else "active"
    inv["paid_asset"] = result.get("priceCurrency") or ASSET if raw == "paid" else None
    return inv


def verify_signature(body: bytes, timestamp: str | None, signature: str | None) -> bool:
    """Check the webhook headers: Signature = HMAC-SHA256("{Signature-Timestamp}.{body}", webhook secret)."""
    secret = settings.XROCKET_WEBHOOK_SECRET
    if not secret or not timestamp or not signature:
        return False
    mac = hmac.new(secret.encode(), timestamp.encode() + b"." + body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(mac, signature.strip().lower())
