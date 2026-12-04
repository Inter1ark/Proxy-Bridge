"""Order and license business logic shared by routers.

Everything here is synchronous and takes an explicit SQLAlchemy session.
"""

import logging
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import mailer
from .errors import ApiError
from .keys import generate_key, normalize_key
from .models import License, Order, iso_z, to_db, utcnow
from . import plans
from .plans import get_plan
from .providers import cryptopay, xrocket, yookassa

# Crypto invoices (CryptoBot, xRocket): polled, and a payment started in time may confirm after the expiry.
CRYPTO_METHODS = ("cryptobot", "xrocket")
from . import notify

logger = logging.getLogger(__name__)


def issue_license(db: Session, plan_id: str, email: str | None, order: Order | None = None,
                  source: str = "order") -> License:
    """Create a License row for the plan (not committed)."""
    plan = get_plan(plan_id)
    if plan is None:
        raise ValueError(f"unknown plan {plan_id}")
    # The trial day starts at the first activation (see routers/license.py), not at issue time.
    expires_at = None if plan.days is None or plan.id == "trial" else to_db(utcnow() + timedelta(days=plan.days))
    for _ in range(10):
        key = generate_key()
        if db.scalar(select(License.id).where(License.key == key)) is None:
            break
    lic = License(key=key, plan_id=plan.id, email=email or None, expires_at=expires_at,
                  source=source, order=order)
    db.add(lic)
    return lic


def renewable_license(db: Session, raw_key: object) -> License:
    """The license a renewal order may extend. Lifetime keys need no renewal."""
    key = normalize_key(raw_key)
    lic = db.scalar(select(License).where(License.key == key)) if key else None
    if lic is None:
        raise ApiError(404, "key_not_found")
    if lic.revoked:
        raise ApiError(403, "revoked")
    if lic.expires_at is None and lic.plan_id != "trial":
        raise ApiError(400, "lifetime")
    return lic


def addable_license(db: Session, raw_key: object) -> License:
    """The license that may get more device slots: a paid key that is still running."""
    key = normalize_key(raw_key)
    lic = db.scalar(select(License).where(License.key == key)) if key else None
    if lic is None:
        raise ApiError(404, "key_not_found")
    if lic.revoked:
        raise ApiError(403, "revoked")
    if lic.plan_id == "trial":
        raise ApiError(400, "trial")
    if lic.is_expired():
        raise ApiError(410, "expired")
    return lic


def add_devices_quote(lic: License, count: int) -> dict:
    """What `count` more devices cost for this key right now."""
    months = plans.months_left(lic.expires_at, to_db(utcnow()))
    return {"months": months, "rub": plans.add_price_rub(count, months), "stars": plans.add_price_stars(count, months)}


def trim_devices(db: Session, lic: License) -> int:
    """Unbind the devices that no longer fit the key's limit, keeping the most recently used (not committed)."""
    limit = lic.max_devices()
    if len(lic.devices) <= limit:
        return 0
    ordered = sorted(lic.devices, key=lambda d: d.last_seen or d.activated_at, reverse=True)
    for device in ordered[limit:]:
        lic.devices.remove(device)
        db.delete(device)
    return len(ordered) - limit


def _set_devices(db: Session, lic: License, devices: int | None) -> None:
    """Make the key cover `devices` devices in total; None keeps what it has (not committed)."""
    if devices is None:
        return
    lic.extra_devices = max(0, devices - plans.base_devices())
    trim_devices(db, lic)


def _claim(db: Session, order: Order, lic: License, provider_payment_id: str | None) -> bool:
    """Mark the order paid in one statement, so two concurrent checks cannot apply it twice."""
    if provider_payment_id and not order.provider_payment_id:
        order.provider_payment_id = provider_payment_id
    db.flush()
    claimed = db.execute(update(Order).where(Order.id == order.id, Order.status != "paid")
                         .values(status="paid", paid_at=to_db(utcnow()), key=lic.key)
                         .execution_options(synchronize_session=False)).rowcount
    if claimed != 1:
        db.rollback()
        db.refresh(order)
        return False
    return True


def _mark_add_paid(db: Session, order: Order, provider_payment_id: str | None) -> License:
    lic = db.scalar(select(License).where(License.key == order.renew_key))
    if lic is None:
        raise ValueError(f"order {order.id} adds devices to a missing key")
    if order.status == "paid" or not _claim(db, order, lic, provider_payment_id):
        return lic
    lic.extra_devices = min(plans.MAX_TOTAL_DEVICES - plans.base_devices(),
                            (lic.extra_devices or 0) + (order.add_devices or 0))
    db.commit()
    db.refresh(order)
    logger.info("Order %s paid, key %s got %s more device(s), limit %s", order.token, lic.key,
                order.add_devices, lic.max_devices())
    mailer.send_devices_email(order.email or lic.email, lic.key, order.add_devices or 0, lic.max_devices(), lic.expires_at)
    notify.notify_paid_order(order, lic.key)
    _bot_paid(order, lic)
    return lic


def extend_license(lic: License, plan_id: str) -> None:
    """Add the plan to the key: days on top of the current end (or from now when it has ended),
    or no end at all for the lifetime plan (not committed)."""
    plan = get_plan(plan_id)
    if plan is None:
        raise ValueError(f"unknown plan {plan_id}")
    if plan.days is None:
        lic.expires_at = None
    else:
        now = to_db(utcnow())
        base = lic.expires_at if lic.expires_at and lic.expires_at > now else now
        lic.expires_at = base + timedelta(days=plan.days)
    lic.plan_id = plan.id


def _mark_renewal_paid(db: Session, order: Order, provider_payment_id: str | None) -> License:
    lic = db.scalar(select(License).where(License.key == order.renew_key))
    if lic is None:
        raise ValueError(f"order {order.id} renews a missing key")
    if order.status == "paid" or not _claim(db, order, lic, provider_payment_id):
        return lic
    extend_license(lic, order.plan_id)
    _set_devices(db, lic, order.devices)
    db.commit()
    db.refresh(order)
    logger.info("Order %s paid, key %s renewed (plan %s)", order.token, lic.key, order.plan_id)
    mailer.send_renewal_email(order.email or lic.email, lic.key, lic.plan_id, lic.expires_at)
    notify.notify_paid_order(order, lic.key)
    _bot_paid(order, lic)
    return lic


def _bot_paid(order: Order, lic: License) -> None:
    """Tell the Telegram sales bot about an order made there (no-op for site orders)."""
    if not getattr(order, "tg_chat_id", None):
        return
    try:
        from .tgbot import hooks
        hooks.order_paid(order, lic)
    except Exception as exc:  # noqa: BLE001
        logger.warning("bot hook for order %s failed: %s", order.id, exc)


def mark_order_paid(db: Session, order: Order, provider_payment_id: str | None = None) -> License:
    """Idempotently mark the order paid, issue exactly one key and email it.
    A renewal order extends its key instead, a devices order only raises its device limit."""
    if order.renew_key and order.add_devices:
        return _mark_add_paid(db, order, provider_payment_id)
    if order.renew_key:
        return _mark_renewal_paid(db, order, provider_payment_id)
    existing = db.scalar(select(License).where(License.order_id == order.id))
    if order.status == "paid" and existing is not None:
        return existing

    if provider_payment_id and not order.provider_payment_id:
        order.provider_payment_id = provider_payment_id

    if existing is None:
        lic = issue_license(db, order.plan_id, order.email, order=order)
    else:
        lic = existing
    if order.devices:
        lic.extra_devices = max(0, order.devices - plans.base_devices())
    order.status = "paid"
    order.paid_at = to_db(utcnow())
    order.key = lic.key
    try:
        db.commit()
    except IntegrityError:
        # A concurrent request already issued the license for this order.
        db.rollback()
        db.refresh(order)
        lic = db.scalar(select(License).where(License.order_id == order.id))
        if lic is None:
            raise
        return lic

    logger.info("Order %s paid, key issued (plan %s)", order.token, order.plan_id)
    mailer.send_key_email(order.email, lic.key, order.plan_id, devices=lic.max_devices())
    notify.notify_paid_order(order, lic.key)
    _bot_paid(order, lic)
    return lic


def mark_order_canceled(db: Session, order: Order) -> None:
    if order.status == "pending":
        order.status = "canceled"
        db.commit()


def amount_matches_order(amount: dict, order: Order) -> bool:
    """The provider charged exactly what the order was created for (plan, devices, added devices)."""
    if get_plan(order.plan_id) is None:
        return False
    if (amount.get("currency") or "RUB") != "RUB":
        return False
    try:
        return Decimal(str(amount.get("value"))) == Decimal(order.amount_rub)
    except (InvalidOperation, TypeError):
        return False


def _record_yookassa_details(order: Order, payment: dict) -> None:
    """Store fail reason, payment method and income from a YooKassa payment (not committed)."""
    reason = payment.get("cancellation_reason")
    if reason:
        order.fail_reason = str(reason)[:64]
    pay_type = payment.get("payment_method_type")
    if pay_type:
        order.pay_type = str(pay_type)[:32]
    income = payment.get("income_amount")
    if income not in (None, ""):
        try:
            order.income_rub = float(Decimal(str(income)))
        except (InvalidOperation, TypeError, ValueError):
            pass
    order.checked_at = to_db(utcnow())


def _record_cryptobot_details(order: Order, invoice: dict) -> None:
    """Store the paid asset and the expiry reason from a CryptoBot invoice (not committed)."""
    asset = invoice.get("paid_asset")
    if asset:
        order.pay_type = str(asset)[:32]
    if invoice.get("status") == "expired":
        order.fail_reason = "expired"
    order.checked_at = to_db(utcnow())


def apply_yookassa_payment(db: Session, order: Order, payment: dict) -> bool:
    """Apply a payment fetched from the YooKassa API. Returns True when marked paid."""
    status = payment.get("status")
    payment_id = payment.get("id")
    same_payment = not (order.provider_payment_id and payment_id and order.provider_payment_id != payment_id)
    if same_payment:
        _record_yookassa_details(order, payment)
    if status == "succeeded":
        if not amount_matches_order(payment.get("amount") or {}, order):
            logger.warning("YooKassa payment %s amount mismatch for order %s: %s",
                           payment_id, order.token, payment.get("amount"))
            db.commit()
            return False
        if not same_payment:
            logger.warning("YooKassa payment id mismatch for order %s", order.token)
            db.commit()
            return False
        mark_order_paid(db, order, provider_payment_id=payment_id)
        db.commit()
        return True
    if status == "canceled":
        mark_order_canceled(db, order)
    db.commit()
    return False


def is_late_crypto(order) -> bool:
    """A CryptoBot order canceled because its invoice expired. CryptoBot still accepts a payment
    that was started before the expiry and later reports the invoice as paid."""
    return order.method in CRYPTO_METHODS and order.status == "canceled" and order.fail_reason == "expired"


def check_order_with_provider(db: Session, order: Order, any_status: bool = False) -> Order:
    """Ask the provider for the current status and update the order.

    By default only pending orders are checked. With any_status=True paid and
    canceled orders are fetched too, but for them only the details
    (fail_reason, pay_type, income_rub, checked_at) are updated, never the status.
    """
    if not order.provider_payment_id:
        return order
    late = is_late_crypto(order)
    if order.status != "pending" and not any_status and not late:
        return order
    may_change_status = order.status == "pending" or late
    try:
        if order.method == "yookassa":
            payment = yookassa.get_payment(order.provider_payment_id)
            if may_change_status:
                apply_yookassa_payment(db, order, payment)
            else:
                if not payment.get("id") or payment.get("id") == order.provider_payment_id:
                    _record_yookassa_details(order, payment)
                db.commit()
        elif order.method in CRYPTO_METHODS:
            crypto = xrocket if order.method == "xrocket" else cryptopay
            invoice = crypto.get_invoice(order.provider_payment_id)
            if invoice is None:
                return order
            _record_cryptobot_details(order, invoice)
            inv_status = invoice.get("status")
            if may_change_status and inv_status == "paid":
                mark_order_paid(db, order)
            elif may_change_status and inv_status == "expired":
                mark_order_canceled(db, order)
            db.commit()
    except (yookassa.YooKassaError, cryptopay.CryptoPayError, xrocket.XRocketError) as exc:
        db.rollback()
        logger.error("Provider check failed for order %s: %s", order.token, exc)
    return order


def backfill_provider_details(limit: int = 500, db: Session | None = None) -> dict:
    """One-shot: re-check orders of any status that were never checked (checked_at IS NULL).

    Paid and canceled orders only get their details filled; a pending order may
    become paid or canceled exactly like in the regular poller. Not run at startup.
    """
    own_session = db is None
    if own_session:
        from . import db as dbmod
        db = dbmod.SessionLocal()
    counts = {"total": 0, "checked": 0, "failed": 0, "became_paid": 0, "became_canceled": 0}
    try:
        orders = db.scalars(select(Order)
                            .where(Order.checked_at.is_(None), Order.provider_payment_id.isnot(None))
                            .order_by(Order.id.desc())
                            .limit(limit)).all()
        counts["total"] = len(orders)
        for order in orders:
            before = order.status
            try:
                check_order_with_provider(db, order, any_status=True)
            except Exception as exc:  # noqa: BLE001
                db.rollback()
                logger.warning("backfill: order %s failed: %s", order.id, exc)
            if order.checked_at is None:
                counts["failed"] += 1
                continue
            counts["checked"] += 1
            if before == "pending" and order.status == "paid":
                counts["became_paid"] += 1
            elif before == "pending" and order.status == "canceled":
                counts["became_canceled"] += 1
        counts["remaining"] = db.scalar(select(func.count(Order.id))
                                        .where(Order.checked_at.is_(None),
                                               Order.provider_payment_id.isnot(None))) or 0
    finally:
        if own_session:
            db.close()
    return counts


def order_to_dict(order: Order, admin: bool = False, db: Session | None = None) -> dict:
    data = {
        "status": order.status,
        "plan_id": order.plan_id,
        "email": order.email,
        "key": order.key if order.status == "paid" else None,
        "method": order.method,
    }
    if order.devices and order.devices > plans.base_devices():
        data["devices"] = order.devices
    if order.renew_key:
        data["add_devices" if order.add_devices else "renew"] = order.add_devices or True
        lic = db.scalar(select(License).where(License.key == order.renew_key)) if db is not None else None
        if lic is not None:
            data["expires_at"] = iso_z(lic.expires_at)
            data["max_devices"] = lic.max_devices()
    if order.method == "stars":
        from .stars import bot_link
        data["amount_stars"] = order.amount_stars
        data["tg_url"] = bot_link(order.token) if order.status == "pending" else None
    if admin:
        data.update({
            "token": order.token,
            "amount_rub": order.amount_rub,
            "provider_payment_id": order.provider_payment_id,
            "created_at": iso_z(order.created_at),
            "paid_at": iso_z(order.paid_at),
        })
    return data
