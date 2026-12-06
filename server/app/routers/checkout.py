"""Payment endpoints used by the site: plans, checkout, order status."""

import logging
import re
import secrets

import time
from collections import deque

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import stars
from ..admin_auth import client_ip
from ..config import settings
from ..db import get_db
from ..errors import ApiError
from ..models import Order, iso_z
from .. import plans as pricing
from ..orders import add_devices_quote, addable_license, check_order_with_provider, order_to_dict, renewable_license
from ..plans import get_public_plan, plans_list
from ..providers import cryptopay, xrocket, yookassa

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["checkout"])

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
METHODS = ("yookassa", "cryptobot", "xrocket", "stars")


class CheckoutRequest(BaseModel):
    plan_id: str = ""
    email: str = ""
    method: str = ""
    renew_key: str = ""  # extend this key instead of issuing a new one
    devices: int | None = None  # devices the plan must cover (2 are included)
    add_devices: int | None = None  # only add this many device slots to renew_key


def _mask_email(email: str | None) -> str:
    if not email or "@" not in email:
        return ""
    name, domain = email.split("@", 1)
    return (name[:2] + "***" if len(name) > 2 else name[:1] + "***") + "@" + domain


# reserved and placeholder domains: scripts and agents that poke the checkout use these (06.12.2026: five invoices
# from one AWS address with user@example.com), a real buyer never does
FAKE_DOMAINS = {"example.com", "example.net", "example.org", "example.ru", "test.com", "test.ru", "localhost", "invalid", "email.com", "mail.com.invalid"}


def is_valid_email(value: str) -> bool:
    if not value or len(value) > 254 or EMAIL_RE.match(value) is None:
        return False
    return value.rsplit("@", 1)[-1].lower() not in FAKE_DOMAINS


# checkout rate limit per client address: an invoice at the provider costs nothing but it is still spam
CHECKOUT_WINDOW = 15 * 60
_recent: dict[str, deque] = {}


def _throttle(request: Request | None) -> None:
    if request is None:
        return
    ip = client_ip(request) or "?"
    now = time.time()
    q = _recent.setdefault(ip, deque())
    while q and q[0] < now - CHECKOUT_WINDOW:
        q.popleft()
    if len(q) >= settings.CHECKOUT_RATE_LIMIT:
        logger.warning("checkout throttled for %s", ip)
        raise ApiError(429, "too_many_orders")
    q.append(now)
    if len(_recent) > 5000:  # keep the map small
        for k in [k for k, v in _recent.items() if not v or v[-1] < now - CHECKOUT_WINDOW]:
            _recent.pop(k, None)


@router.get("/plans")
def plans():
    return plans_list()


@router.get("/renew/{key}")
def renew_info(key: str, db: Session = Depends(get_db)):
    """What the buy page shows before extending a key: its plan and end date, not the full email."""
    lic = renewable_license(db, key)
    return {"ok": True, "key": lic.key, "plan_id": lic.plan_id, "expires_at": iso_z(lic.expires_at),
            "expired": lic.is_expired(), "email_hint": _mask_email(lic.email), "has_email": bool(lic.email),
            "max_devices": lic.max_devices(), "device_count": len(lic.devices)}


@router.get("/devices/{key}")
def devices_info(key: str, db: Session = Depends(get_db)):
    """What the buy page shows before adding devices to a key: its limit and the price of each step."""
    lic = addable_license(db, key)
    room = max(0, pricing.MAX_TOTAL_DEVICES - lic.max_devices())
    quotes = {n: add_devices_quote(lic, n) for n in range(1, room + 1)}
    return {"ok": True, "key": lic.key, "plan_id": lic.plan_id, "expires_at": iso_z(lic.expires_at),
            "email_hint": _mask_email(lic.email), "has_email": bool(lic.email),
            "max_devices": lic.max_devices(), "device_count": len(lic.devices), "can_add": room,
            "months": quotes[1]["months"] if quotes else None,
            "price_rub": {str(n): q["rub"] for n, q in quotes.items()},
            "price_stars": {str(n): q["stars"] for n, q in quotes.items()}}


def _create_payment(method: str, amount_rub: int, description: str, token: str) -> tuple[str, str]:
    try:
        if method == "yookassa":
            payment = yookassa.create_payment(amount_rub, description, token, settings.return_url(token))
            return payment["id"], payment["confirmation_url"]
        crypto = xrocket if method == "xrocket" else cryptopay
        invoice = crypto.create_invoice(amount_rub, description, token, paid_btn_url=settings.return_url(token))
        return invoice["invoice_id"], invoice["pay_url"]
    except (yookassa.YooKassaError, cryptopay.CryptoPayError, xrocket.XRocketError) as exc:
        logger.error("Checkout provider error (%s): %s", method, exc)
        raise ApiError(400, "provider_error")


def _checkout_add_devices(req: CheckoutRequest, db: Session) -> dict:
    lic = addable_license(db, req.renew_key)
    count = req.add_devices or 0
    if count < 1 or lic.max_devices() + count > pricing.MAX_TOTAL_DEVICES:
        raise ApiError(400, "bad_devices")
    email = (req.email or "").strip().lower() or (lic.email or "")
    if not is_valid_email(email):
        raise ApiError(400, "bad_email")
    if req.method not in METHODS:
        raise ApiError(400, "bad_method")
    quote = add_devices_quote(lic, count)
    plan = get_public_plan(lic.plan_id)
    if plan is None:
        raise ApiError(400, "bad_plan")
    if req.method == "stars":
        if not settings.STARS_BOT_USERNAME or not quote["stars"]:
            raise ApiError(400, "provider_error")
        order = stars.new_order(db, plan, email, renew_key=lic.key, add_devices=count, amount_stars=quote["stars"])
        return {"order_token": order.token, "pay_url": stars.bot_link(order.token)}
    token = secrets.token_urlsafe(24)
    description = f"ProxyBridge: дополнительные устройства ({count}) к ключу"
    provider_id, pay_url = _create_payment(req.method, quote["rub"], description, token)
    db.add(Order(token=token, plan_id=plan.id, email=email, method=req.method, amount_rub=quote["rub"],
                 provider_payment_id=provider_id, renew_key=lic.key, add_devices=count))
    db.commit()
    return {"order_token": token, "pay_url": pay_url}


@router.post("/checkout")
def checkout(req: CheckoutRequest, request: Request = None, db: Session = Depends(get_db)):
    _throttle(request)
    if req.add_devices:
        return _checkout_add_devices(req, db)
    plan = get_public_plan(req.plan_id)
    if plan is None:
        raise ApiError(400, "bad_plan")
    lic = renewable_license(db, req.renew_key) if (req.renew_key or "").strip() else None
    email = (req.email or "").strip().lower()
    if not email and lic is not None and lic.email:
        email = lic.email  # a renewal may skip the email: the receipt goes to the key's address
    if not is_valid_email(email):
        raise ApiError(400, "bad_email")
    if req.method not in METHODS:
        raise ApiError(400, "bad_method")
    renew_key = lic.key if lic is not None else None
    # A renewal keeps the key's device count unless the buyer picked another one.
    devices = req.devices if req.devices is not None else (lic.max_devices() if lic is not None else pricing.base_devices())
    if not pricing.valid_devices(devices):
        raise ApiError(400, "bad_devices")
    amount_rub = pricing.price_rub(plan, devices)
    if req.method == "stars":
        # Paid in the bot: the buyer opens it with /start <token> and gets the invoice there.
        if not settings.STARS_BOT_USERNAME or not plan.price_stars:
            raise ApiError(400, "provider_error")
        order = stars.new_order(db, plan, email, renew_key=renew_key, devices=devices)
        return {"order_token": order.token, "pay_url": stars.bot_link(order.token)}

    token = secrets.token_urlsafe(24)  # 32 url-safe characters
    description = f"ProxyBridge: {'продление ключа, ' if renew_key else ''}{plan.title}"
    if devices > pricing.base_devices():
        description += f", устройств: {devices}"
    provider_id, pay_url = _create_payment(req.method, amount_rub, description, token)

    order = Order(token=token, plan_id=plan.id, email=email, method=req.method, amount_rub=amount_rub,
                  provider_payment_id=provider_id, renew_key=renew_key, devices=devices)
    db.add(order)
    db.commit()
    return {"order_token": token, "pay_url": pay_url}


def _get_order(db: Session, token: str) -> Order:
    order = db.scalar(select(Order).where(Order.token == token))
    if order is None:
        raise ApiError(404, "not_found")
    return order


@router.get("/order/{token}")
def get_order(token: str, db: Session = Depends(get_db)):
    return order_to_dict(_get_order(db, token), db=db)


@router.post("/order/{token}/check")
def check_order(token: str, db: Session = Depends(get_db)):
    order = _get_order(db, token)
    order = check_order_with_provider(db, order)
    return order_to_dict(order, db=db)
