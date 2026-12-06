"""In-app proxy store: catalog, orders, payments, fulfillment and usage sync.

Products:
  dc        dedicated datacenter proxy for a fixed term, unlimited traffic
  isp       dedicated static residential (ISP) proxy for 1 to 12 months, unlimited traffic
  dc_renew  one more term for a dedicated proxy, dc or isp (vendor auto renewal is armed once)
  traffic   pay per GB port: country, optional region and city, type, rotation
  topup     more GB for an existing traffic port

Flow: order -> payment (YooKassa / CryptoBot) -> fulfill = queued -> the store
worker creates the proxy at the vendor -> done. Vendor names never reach the
client and proxies are created without a name.
"""

import json
import logging
import re
import secrets
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import quote

import httpx
from sqlalchemy import and_, or_, select, update
from sqlalchemy.orm import Session

from .. import notify
from ..config import settings
from ..errors import ApiError
from ..keys import normalize_key
from ..models import License, StoreOrder, StoreProxy, from_db, iso_z, to_db, utcnow
from ..providers import cryptopay, xrocket, yookassa
from . import pricing

try:
    # Vendor adapters are deployed with the server and are not in the public repository.
    from . import dedicated, traffic
except ImportError:  # pragma: no cover
    from . import _no_vendor as dedicated, _no_vendor as traffic

logger = logging.getLogger("proxybridge.store")

PRODUCTS = ("dc", "isp", "dc_renew", "traffic", "topup")
DEDICATED_KINDS = ("dc", "isp")
METHODS = ("yookassa", "cryptobot", "xrocket")
ROTATIONS = ("static", "interval", "request")
TTL_MAX = 1440
PAYMENT_MAX_AGE = timedelta(days=2)
LATE_CRYPTO_AGE = timedelta(hours=6)  # expired crypto orders are watched this long for a late payment
PROBE_URL = "http://ip-api.com/json/?fields=status,countryCode"
PROBE_GIVE_UP = timedelta(minutes=3)
DEDICATED_GIVE_UP = timedelta(minutes=30)
VENDOR_COOLDOWN_SEC = 3600
_cooldown: dict[tuple[str, str], float] = {}   # (kind, country) -> until: the vendor canceled a purchase there, do not sell it for a while
_used_product: dict[int, str] = {}              # order id -> vendor product id bought (to pick another one on a retry)
_bad_products: dict[str, float] = {}            # vendor product id -> until: the vendor canceled it, skip it for a day
BAD_PRODUCT_SEC = 24 * 3600


def _vendor_item(kind: str, code: str, days: int, exclude: tuple[str, ...] = ()) -> dict | None:
    """In-stock vendor product for the country/term, cheapest first, skipping products that just failed.
    Returns None while the (kind, country) is in cooldown after a vendor cancellation."""
    if _cooldown.get((kind, code), 0) > time.time():
        return None
    prods = None
    try:
        prods = dedicated._products("residential_static" if kind == "isp" else "datacenter")  # noqa: SLF001
    except Exception:  # noqa: BLE001
        prods = None
    now = time.time()
    skip = set(exclude) | {pid for pid, until in _bad_products.items() if until > now}
    if prods:
        cands = [x for x in prods if str(x.get("location_country_code") or "").upper() == code and _int(x.get("days"), 0) == days
                 and x.get("stock_status") == "in_stock" and x.get("id") not in skip]
        if cands:
            # many providers share one price (US: 28 ISPs at $5.39): spread purchases instead of always hitting the first one
            best = min(dedicated.product_price(x) for x in cands)
            tier = [x for x in cands if dedicated.product_price(x) <= best + 0.01]
            return secrets.choice(tier)
        if exclude or skip:
            return None
    item = dedicated.isp_product(code, days) if kind == "isp" else dedicated.dc_product(code, days)
    return None if item and item.get("id") in exclude else item
SYNC_EVERY_SEC = 600

_HWID_RE = re.compile(r"^[0-9a-f]{64}$")
COUNTRY_NAMES: dict[str, list[str]] = json.loads(
    (Path(__file__).with_name("countries.json")).read_text(encoding="utf-8"))


def country_info(code: str) -> dict:
    code = (code or "").upper()
    ru, en = COUNTRY_NAMES.get(code, [code, code])
    return {"code": code, "ru": ru, "en": en}


# ----------------------------------------------------------------------------
# Auth: the client identifies itself with its license key and device id.
# ----------------------------------------------------------------------------

_CABINET_RE = re.compile(r"^W-[A-Za-z0-9_-]{30}$")


class WebOwner:
    """A buyer on the website: identified by a secret cabinet token kept in the browser."""

    def __init__(self, token: str):
        self.key = token


def auth(db: Session, key: str, hwid: str, cabinet: str = ""):
    """License key + device id (app) or a cabinet token (website). Returns an object with .key."""
    if cabinet:
        if not _CABINET_RE.match(cabinet):
            raise ApiError(400, "bad_request")
        return WebOwner(cabinet)
    k = normalize_key(key or "")
    h = (hwid or "").strip().lower()
    if k is None or not _HWID_RE.match(h):
        raise ApiError(400, "bad_request")
    lic = db.scalar(select(License).where(License.key == k))
    if lic is None:
        raise ApiError(404, "not_found")
    if lic.revoked:
        raise ApiError(403, "revoked")
    if lic.is_expired():
        raise ApiError(410, "expired")
    if not any(d.hwid == h for d in lic.devices):
        raise ApiError(403, "not_activated")
    return lic


# ----------------------------------------------------------------------------
# Catalog
# ----------------------------------------------------------------------------

def catalog() -> dict:
    out: dict = {"methods": list(METHODS), "dc": None, "isp": None, "traffic": None}
    if not settings.STORE_ENABLED:
        return out
    if dedicated.accounts():
        try:
            out["dc"] = dc_catalog()
        except dedicated.DedicatedError as exc:
            logger.warning("catalog: dedicated list failed: %s", exc)
        try:
            out["isp"] = isp_catalog()
        except dedicated.DedicatedError as exc:
            logger.warning("catalog: isp list failed: %s", exc)
    if traffic.accounts():
        try:
            rate = pricing.usd_rub()
            prices = {t: round(pricing.gb_price_rub(t, rate), 2) for t in pricing.usd_per_gb()}
            countries = []
            for c in traffic.countries():
                info = country_info(c["code"])
                info["id"] = c["id"]
                countries.append(info)
            out["traffic"] = {"gb_price_rub": prices, "min_gb": settings.STORE_MIN_GB,
                              "max_gb": settings.STORE_MAX_GB, "ttl_max": TTL_MAX, "countries": countries}
        except (traffic.TrafficError, pricing.PriceError) as exc:
            logger.warning("catalog: traffic list failed: %s", exc)
    return out


def dc_catalog() -> dict | None:
    """Terms with prices and, for each term, the countries in stock. Keeps price_rub/days/countries of the
    one-month term at the top level: clients before 3.6.18 read only those."""
    terms, all_codes = [], set()
    for m in pricing.dc_months():
        codes = dedicated.dc_countries(pricing.dc_days(m))
        if codes:
            terms.append({"months": m, "days": pricing.dc_days(m), "price_rub": pricing.dc_price_rub(m),
                          "price_rub_month": pricing.dc_month_price_rub(m), "countries": codes})
            all_codes.update(codes)
    if not terms:
        return None
    first = terms[0]
    return {"price_rub": first["price_rub"], "days": first["days"], "price_rub_month": pricing.dc_month_price_rub(1),
            "terms": terms, "countries": [country_info(c) for c in sorted(all_codes)]}


def isp_catalog() -> dict | None:
    """Terms with prices and, for each term, the countries in stock."""
    terms, all_codes = [], set()
    for m in pricing.isp_months():
        codes = dedicated.isp_countries(pricing.isp_days(m))
        if codes:
            terms.append({"months": m, "days": pricing.isp_days(m), "price_rub": pricing.isp_price_rub(m),
                          "price_rub_month": pricing.isp_month_price_rub(m), "countries": codes})
            all_codes.update(codes)
    if not terms:
        return None
    return {"price_rub_month": settings.STORE_ISP_PRICE_RUB, "terms": terms,
            "countries": [country_info(c) for c in sorted(all_codes)]}


def _isp_months_of(db: Session, p: StoreProxy) -> int:
    """The term a static residential proxy was bought for (its renewals use the same term)."""
    return _months_of(db, p)


def _months_of(db: Session, p: StoreProxy) -> int:
    """The term a dedicated proxy (dc or isp) was bought for; proxies bought before terms existed count as one month."""
    order = db.scalar(select(StoreOrder).where(StoreOrder.product == p.kind, StoreOrder.proxy_id == p.id))
    m = _int(json.loads(order.params or "{}").get("months"), 1) if order else 1
    return m if 1 <= m <= 12 else 1


def _term_days(kind: str, params: dict) -> int:
    months = _int(params.get("months"), 1)
    return pricing.isp_days(months) if kind == "isp" else pricing.dc_days(months)


def states(country_id: int) -> list[dict]:
    try:
        return traffic.states(int(country_id))
    except (traffic.TrafficError, ValueError, TypeError):
        raise ApiError(502, "vendor_error")


def cities(country_id: int, state_id: int) -> list[dict]:
    try:
        return traffic.cities(int(country_id), int(state_id))
    except (traffic.TrafficError, ValueError, TypeError):
        raise ApiError(502, "vendor_error")


def availability(country_code: str, ptype: str) -> bool:
    if ptype not in pricing.TRAFFIC_TYPES:
        raise ApiError(400, "bad_request")
    try:
        return traffic.available(country_code, ptype)
    except traffic.TrafficError:
        raise ApiError(502, "vendor_error")


# ----------------------------------------------------------------------------
# Validation and prices
# ----------------------------------------------------------------------------

def _int(value, default=None):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _own_proxy(db: Session, lic: License, proxy_id) -> StoreProxy:
    p = db.get(StoreProxy, _int(proxy_id, 0) or 0)
    if p is None or p.license_key != lic.key:
        raise ApiError(404, "proxy_not_found")
    return p


def validate(db: Session, lic: License, product: str, params: dict) -> tuple[dict, int, float]:
    """Check an order and return (clean params, price RUB, our cost USD)."""
    params = params or {}
    if product not in PRODUCTS:
        raise ApiError(400, "bad_product")
    if product == "dc":
        code = str(params.get("country") or "").upper()
        months = _int(params.get("months"), 1)
        if months not in pricing.dc_months():
            raise ApiError(400, "bad_months")
        try:
            item = _vendor_item("dc", code, pricing.dc_days(months))
        except dedicated.DedicatedError:
            raise ApiError(502, "vendor_error")
        if item is None:
            raise ApiError(409, "unavailable")
        return {"country": code, "months": months}, pricing.dc_price_rub(months), dedicated.product_price(item)

    if product == "isp":
        code = str(params.get("country") or "").upper()
        months = _int(params.get("months"), 1)
        if months not in pricing.isp_months():
            raise ApiError(400, "bad_months")
        try:
            item = _vendor_item("isp", code, pricing.isp_days(months))
        except dedicated.DedicatedError:
            raise ApiError(502, "vendor_error")
        if item is None:
            raise ApiError(409, "unavailable")
        return {"country": code, "months": months}, pricing.isp_price_rub(months), dedicated.product_price(item)

    if product == "dc_renew":
        p = _own_proxy(db, lic, params.get("proxy_id"))
        expires = from_db(p.expires_at)
        if p.kind not in DEDICATED_KINDS or p.status != "active" or not expires or expires <= utcnow() + timedelta(minutes=30):
            raise ApiError(409, "cannot_renew")
        if p.renew_pending > 0 or _open_order_for(db, p.id):
            raise ApiError(409, "renew_pending")
        if p.kind == "isp":
            months = _isp_months_of(db, p)
            try:
                item = dedicated.isp_product(p.country_code, pricing.isp_days(months))
            except dedicated.DedicatedError:
                item = None
            cost = dedicated.product_price(item) if item else 0.0
            return {"proxy_id": p.id}, pricing.isp_price_rub(months), cost
        months = _months_of(db, p)
        try:
            item = dedicated.dc_product(p.country_code, pricing.dc_days(months))
        except dedicated.DedicatedError:
            item = None
        cost = dedicated.product_price(item) if item else 0.0
        return {"proxy_id": p.id}, pricing.dc_price_rub(months), cost

    gb = _int(params.get("gb"), 0)
    if not settings.STORE_MIN_GB <= gb <= settings.STORE_MAX_GB:
        raise ApiError(400, "bad_gb")

    if product == "topup":
        p = _own_proxy(db, lic, params.get("proxy_id"))
        if p.kind != "traffic" or p.status not in ("active", "exhausted"):
            raise ApiError(409, "cannot_topup")
        if p.gb_total + gb > 10_000:
            raise ApiError(400, "bad_gb")
        try:
            return {"proxy_id": p.id, "gb": gb}, pricing.traffic_price_rub(p.ptype, gb), \
                pricing.traffic_cost_usd(p.ptype, gb)
        except pricing.PriceError:
            raise ApiError(503, "price_unavailable")

    # product == "traffic"
    ptype = str(params.get("type") or "")
    rotation = str(params.get("rotation") or "")
    if ptype not in pricing.usd_per_gb() or rotation not in ROTATIONS:
        raise ApiError(400, "bad_request")
    ttl = None
    if rotation == "interval":
        ttl = _int(params.get("ttl"), 0)
        if not 1 <= ttl <= TTL_MAX:
            raise ApiError(400, "bad_ttl")
    try:
        country = traffic.country_by_code(str(params.get("country") or ""))
    except traffic.TrafficError:
        raise ApiError(502, "vendor_error")
    if country is None:
        raise ApiError(400, "bad_country")
    clean = {"country": country["code"], "country_id": country["id"], "type": ptype,
             "rotation": rotation, "ttl": ttl, "gb": gb, "state_id": None, "state": None,
             "city_id": None, "city": None}
    state_id = _int(params.get("state_id"))
    if state_id:
        st = next((s for s in states(country["id"]) if s["id"] == state_id), None)
        if st is None:
            raise ApiError(400, "bad_state")
        clean.update(state_id=st["id"], state=st["name"])
        city_id = _int(params.get("city_id"))
        if city_id:
            ct = next((c for c in cities(country["id"], st["id"]) if c["id"] == city_id), None)
            if ct is None:
                raise ApiError(400, "bad_city")
            clean.update(city_id=ct["id"], city=ct["name"])
    if not availability(country["code"], ptype):
        raise ApiError(409, "unavailable")
    try:
        return clean, pricing.traffic_price_rub(ptype, gb), pricing.traffic_cost_usd(ptype, gb)
    except pricing.PriceError:
        raise ApiError(503, "price_unavailable")


def _open_order_for(db: Session, proxy_id: int) -> bool:
    """A paid renewal for this proxy that is not processed yet."""
    rows = db.scalars(select(StoreOrder).where(StoreOrder.product == "dc_renew",
                                               StoreOrder.status == "paid",
                                               StoreOrder.fulfill.in_(("queued", "working")))).all()
    return any(json.loads(o.params or "{}").get("proxy_id") == proxy_id for o in rows)


# ----------------------------------------------------------------------------
# Vendor capacity: never take money we cannot turn into a proxy.
# ----------------------------------------------------------------------------

def _traffic_committed_usd(db: Session, acc: traffic.Account) -> float:
    """What the not yet used GB of live ports on the account will still cost us."""
    total = 0.0
    for p in db.scalars(select(StoreProxy).where(StoreProxy.vendor == "traffic", StoreProxy.account == acc.fp,
                                                 StoreProxy.status.in_(("provisioning", "active")))).all():
        left = max(p.gb_total * traffic.BYTES_PER_GB - p.bytes_used, 0) / traffic.BYTES_PER_GB
        total += left * (acc.cost(p.ptype) or 0)
    return total


def pick_traffic_account(db: Session, ptype: str, gb: int, prefer_fp: str | None = None) -> traffic.Account | None:
    """The cheapest account for the type that can pay for the GB.

    Accounts whose cost for the type is above the ceiling (STORE_TRAFFIC_MAX_COST, by default the
    selling basis) are never used, and accounts without enough free balance are skipped silently.
    """
    ceiling = pricing.max_cost_per_gb().get(ptype)
    if ceiling is None:
        return None
    accs = [a for a in traffic.accounts() if a.cost(ptype) is not None and a.cost(ptype) <= ceiling + 1e-9]
    if prefer_fp:
        accs = [a for a in accs if a.fp == prefer_fp]
    balances = _balances_parallel(accs)
    best, best_key = None, None
    for acc in accs:
        need = acc.cost(ptype) * gb
        bal = balances.get(acc.fp)
        if bal is None:
            continue
        free = bal - _traffic_committed_usd(db, acc)
        if free < need:
            continue
        key = (acc.cost(ptype), -free)
        if best_key is None or key < best_key:
            best, best_key = acc, key
    return best


def _balances_parallel(accs: list) -> dict[str, float]:
    """Vendor balances by account fingerprint, fetched concurrently (each one is a network call
    unless cached). Accounts whose balance cannot be read are left out."""
    def one(acc):
        try:
            return acc.fp, traffic.balance(acc)
        except traffic.TrafficError as exc:
            logger.warning("traffic balance %s failed: %s", acc.fp, exc)
            return acc.fp, None
    if not accs:
        return {}
    with ThreadPoolExecutor(max_workers=min(16, len(accs))) as pool:
        return {fp: bal for fp, bal in pool.map(one, accs) if bal is not None}


_dedicated_unreachable = {"flag": False}


def pick_dedicated_account(cost_usd: float, prefer_fp: str | None = None) -> dedicated.Account | None:
    """First account whose balance covers the cost. Sets _dedicated_unreachable when the vendor API
    answered for none of the accounts: that is an outage (egress proxies, vendor), not a lack of money."""
    accs = dedicated.accounts()
    if prefer_fp:
        accs = [a for a in accs if a.fp == prefer_fp]
    failed = 0
    for acc in accs:
        try:
            if dedicated.balance(acc) >= cost_usd:
                _dedicated_unreachable["flag"] = False
                return acc
        except dedicated.DedicatedError as exc:
            failed += 1
            logger.warning("dedicated balance %s failed: %s", acc.fp, exc)
    _dedicated_unreachable["flag"] = bool(accs) and failed == len(accs)
    return None


def ensure_capacity(db: Session, lic: License, product: str, params: dict, cost_usd: float) -> None:
    if product in ("dc", "isp", "dc_renew"):
        prefer = None
        if product == "dc_renew":
            prefer = _own_proxy(db, lic, params["proxy_id"]).account
        ok = pick_dedicated_account(cost_usd, prefer) is not None
        if not ok and _dedicated_unreachable["flag"]:
            _notify_once("vendor_down:dedicated",
                         f"⚠️ Магазин прокси: API поставщика выделенных прокси не отвечает ни по одному аккаунту (исходящие прокси "
                         f"DEDICATED_HTTP_PROXY или сам сервис), заказ отклонён ({_product_title_raw(product, params)}, "
                         f"${cost_usd:.2f}). Это не нехватка денег.", every_sec=3600)
            raise ApiError(409, "out_of_stock")
    elif product == "topup":
        p = _own_proxy(db, lic, params["proxy_id"])
        ok = pick_traffic_account(db, p.ptype, params["gb"], p.account) is not None
    else:
        ok = pick_traffic_account(db, params["type"], params["gb"]) is not None
    if not ok:
        logger.warning("store: order refused, no vendor capacity: %s %s cost $%.2f key=%s", product, json.dumps(params, ensure_ascii=False), cost_usd, (lic.key or "")[:10])
        _notify_once("capacity:" + product + str(params.get("type", "")),
                     f"⚠️ Магазин прокси: ни на одном аккаунте не хватает денег, заказ отклонён "
                     f"({_product_title_raw(product, params)}, ${cost_usd:.2f}).", every_sec=12 * 3600)
        raise ApiError(409, "out_of_stock")


# ----------------------------------------------------------------------------
# Orders and payments
# ----------------------------------------------------------------------------

def return_url(token: str = "", web: bool = False) -> str:
    if web:
        return settings.BASE_URL + "/kupit-proksi/?order=" + token
    return settings.BASE_URL + "/store-paid.html"


def _bot_event(order: StoreOrder, event: str, proxy: StoreProxy | None = None) -> None:
    """Tell the Telegram sales bot about an order made there (no-op for site and app orders)."""
    if not getattr(order, "tg_chat_id", None):
        return
    try:
        from ..tgbot import hooks
        hooks.store_event(order, event, proxy)
    except Exception as exc:  # noqa: BLE001
        logger.warning("store: bot hook %s for %s failed: %s", event, order.id, exc)


def create_order(db: Session, lic: License, product: str, params: dict, method: str,
                 return_to: str | None = None) -> StoreOrder:
    """return_to: where the payment page sends the buyer back (the Telegram bot passes its deep link)."""
    web = isinstance(lic, WebOwner)
    if not settings.STORE_ENABLED:
        raise ApiError(503, "store_disabled")
    if method not in METHODS:
        raise ApiError(400, "bad_method")
    clean, amount, cost = validate(db, lic, product, params)
    ensure_capacity(db, lic, product, clean, cost)

    token = secrets.token_urlsafe(24)
    description = {"dc": "ProxyBridge: прокси на 30 дней", "dc_renew": "ProxyBridge: продление прокси",
                   "isp": f"ProxyBridge: резидентский IP на {clean.get('months')} мес.",
                   "traffic": f"ProxyBridge: прокси, {clean.get('gb')} ГБ",
                   "topup": f"ProxyBridge: трафик {clean.get('gb')} ГБ"}[product]
    try:
        if method == "yookassa":
            payment = yookassa.create_payment(amount, description, token, return_to or return_url(token, web))
            provider_id, pay_url = payment["id"], payment["confirmation_url"]
        else:
            crypto = xrocket if method == "xrocket" else cryptopay
            invoice = crypto.create_invoice(amount, description, "store:" + token,
                                            paid_btn_url=return_to or return_url(token, web))
            provider_id, pay_url = invoice["invoice_id"], invoice["pay_url"]
    except (yookassa.YooKassaError, cryptopay.CryptoPayError, xrocket.XRocketError) as exc:
        logger.error("store checkout provider error (%s): %s", method, exc)
        raise ApiError(400, "provider_error")

    order = StoreOrder(token=token, license_key=lic.key, product=product, params=json.dumps(clean),
                       amount_rub=amount, cost_usd=round(cost, 4), method=method,
                       provider_payment_id=provider_id)
    db.add(order)
    db.commit()
    order.pay_url = pay_url  # not stored
    return order


def _amount_ok(amount: dict, order: StoreOrder) -> bool:
    if (amount.get("currency") or "RUB") != "RUB":
        return False
    try:
        return Decimal(str(amount.get("value"))) == Decimal(order.amount_rub)
    except (InvalidOperation, TypeError):
        return False


def _late_crypto(order: StoreOrder) -> bool:
    """Canceled because the crypto invoice (CryptoBot, xRocket) expired: a payment started in time may still confirm."""
    return order.method != "yookassa" and order.status == "canceled" and order.fail_reason == "expired"


def _mark_paid(db: Session, order: StoreOrder) -> None:
    from_status = "canceled" if _late_crypto(order) else "pending"
    res = db.execute(update(StoreOrder)
                     .where(StoreOrder.id == order.id, StoreOrder.status == from_status)
                     .values(status="paid", paid_at=to_db(utcnow()), fulfill="queued"))
    db.commit()
    db.refresh(order)
    if res.rowcount == 1:
        logger.info("store order %s paid (%s, %s RUB)", order.id, order.product, order.amount_rub)
        notify.send_admin(f"🟩 Магазин прокси: оплата\nТовар: {_product_title(order)}\n"
                          f"Сумма: {order.amount_rub} ₽ ({order.method})\nЗаказ: S{order.id}")
        _bot_event(order, "paid")


def check_payment(db: Session, order: StoreOrder) -> StoreOrder:
    """Ask the payment provider about a pending order (or a late crypto one). Never raises on provider errors."""
    if (order.status != "pending" and not _late_crypto(order)) or not order.provider_payment_id:
        return order
    try:
        if order.method == "yookassa":
            payment = yookassa.get_payment(order.provider_payment_id)
            if payment.get("payment_method_type"):
                order.pay_type = str(payment["payment_method_type"])[:32]
            if payment.get("income_amount") not in (None, ""):
                order.income_rub = float(Decimal(str(payment["income_amount"])))
            order.checked_at = to_db(utcnow())
            status = payment.get("status")
            if status == "succeeded" and payment.get("id") == order.provider_payment_id:
                if _amount_ok(payment.get("amount") or {}, order):
                    db.commit()
                    _mark_paid(db, order)
                    return order
                logger.warning("store order %s amount mismatch: %s", order.id, payment.get("amount"))
            elif status == "canceled":
                order.status = "canceled"
                order.fail_reason = str(payment.get("cancellation_reason") or "")[:64] or None
            db.commit()
        else:
            crypto = xrocket if order.method == "xrocket" else cryptopay
            invoice = crypto.get_invoice(order.provider_payment_id)
            order.checked_at = to_db(utcnow())
            if invoice is None:
                db.commit()
                return order
            if invoice.get("paid_asset"):
                order.pay_type = str(invoice["paid_asset"])[:32]
            if invoice.get("status") == "paid":
                db.commit()
                _mark_paid(db, order)
                return order
            if invoice.get("status") == "expired" and order.status == "pending":
                order.status = "canceled"
                order.fail_reason = "expired"
            db.commit()
    except (yookassa.YooKassaError, cryptopay.CryptoPayError, xrocket.XRocketError, ValueError) as exc:
        db.rollback()
        logger.warning("store payment check %s failed: %s", order.id, exc)
    return order


# ----------------------------------------------------------------------------
# Fulfillment
# ----------------------------------------------------------------------------

def _claim(db: Session, order: StoreOrder, src: str, dst: str) -> bool:
    res = db.execute(update(StoreOrder).where(StoreOrder.id == order.id, StoreOrder.fulfill == src)
                     .values(fulfill=dst))
    db.commit()
    db.refresh(order)
    return res.rowcount == 1


def _done(db: Session, order: StoreOrder, proxy: StoreProxy | None = None) -> None:
    order.fulfill = "done"
    order.fulfilled_at = to_db(utcnow())
    db.commit()
    where = f"{proxy.country_code} {proxy.ptype}" if proxy else ""
    notify.send_admin(f"✅ Магазин прокси: выдано\nТовар: {_product_title(order)} {where}\nЗаказ: S{order.id}")
    _bot_event(order, "done", proxy)


def _fail(db: Session, order: StoreOrder, reason: str, refund: bool) -> None:
    """Give up on an order. With refund=True the outcome at the vendor is known to be "nothing bought"."""
    order.fulfill = "failed"
    order.fulfill_error = reason[:256]
    db.commit()
    refunded_note = "нужен ручной возврат"
    if refund and order.method == "yookassa" and order.provider_payment_id and not order.refunded:
        try:
            yookassa.create_refund(order.provider_payment_id, order.amount_rub, "store-refund-" + order.token)
            order.refunded = True
            db.commit()
            refunded_note = "деньги возвращены автоматически"
        except yookassa.YooKassaError as exc:
            logger.error("store refund for %s failed: %s", order.id, exc)
            refunded_note = "автовозврат не прошёл, верните вручную"
    elif not refund:
        refunded_note = "проверьте у поставщика вручную, возврат не делался"
    logger.error("store order %s failed: %s (%s)", order.id, reason, refunded_note)
    notify.send_admin(f"🟥 Магазин прокси: ошибка выдачи\nТовар: {_product_title(order)}\n"
                      f"Сумма: {order.amount_rub} ₽ ({order.method})\nПричина: {reason[:200]}\n"
                      f"Итог: {refunded_note}\nЗаказ: S{order.id}")
    _bot_event(order, "failed")


def _manual(db: Session, order: StoreOrder, reason: str) -> None:
    order.fulfill = "manual"
    order.fulfill_error = reason[:256]
    db.commit()
    notify.send_admin(f"🟨 Магазин прокси: нужна проверка\nТовар: {_product_title(order)}\n"
                      f"Причина: {reason[:200]}\nЗаказ: S{order.id}")
    _bot_event(order, "manual")


def fulfill(db: Session, order: StoreOrder) -> None:
    if order.status != "paid" or not _claim(db, order, "queued", "working"):
        return
    params = json.loads(order.params or "{}")
    try:
        if order.product == "dc":
            _fulfill_dc(db, order, params)
        elif order.product == "isp":
            _fulfill_dc(db, order, params, kind="isp")
        elif order.product == "dc_renew":
            _fulfill_dc_renew(db, order, params)
        elif order.product == "traffic":
            _fulfill_traffic(db, order, params)
        elif order.product == "topup":
            _fulfill_topup(db, order, params)
    except Exception as exc:  # noqa: BLE001
        logger.exception("store fulfill %s crashed", order.id)
        db.rollback()
        db.refresh(order)
        if order.fulfill == "working":
            _manual(db, order, f"internal error: {type(exc).__name__}")


def _fulfill_dc(db: Session, order: StoreOrder, params: dict, kind: str = "dc") -> None:
    code = params["country"]
    days = _term_days(kind, params)
    try:
        item = _vendor_item(kind, code, days)
    except dedicated.DedicatedError as exc:
        return _fail(db, order, f"catalog: {exc}", refund=True)
    if item is None:
        return _fail(db, order, f"sold out: {code}", refund=True)
    acc = pick_dedicated_account(dedicated.product_price(item))
    if acc is None:
        return _fail(db, order, "vendor balance too low", refund=True)
    p = StoreProxy(license_key=order.license_key, kind=kind, vendor="dedicated", account=acc.fp,
                   country_code=code, ptype="residential" if kind == "isp" else "datacenter", status="provisioning")
    db.add(p)
    db.commit()
    order.proxy_id = p.id
    db.commit()
    try:
        vendor_order = dedicated.buy(acc, item["id"])
    except dedicated.DedicatedError as exc:
        if exc.sent:
            p.status = "failed"
            db.commit()
            return _manual(db, order, f"purchase outcome unknown: {exc}")
        p.status = "failed"
        db.commit()
        return _fail(db, order, f"purchase rejected: {exc}", refund=True)
    p.vendor_id = vendor_order
    order.vendor_order_id = vendor_order
    _used_product[order.id] = str(item["id"])
    db.commit()
    # Stays "working": the worker polls the vendor until the proxy is ready.


def _fulfill_dc_renew(db: Session, order: StoreOrder, params: dict) -> None:
    p = db.get(StoreProxy, params["proxy_id"])
    acc = dedicated.account_by_fp(p.account) if p else None
    if p is None or acc is None or not p.vendor_id:
        return _fail(db, order, "proxy or vendor account missing", refund=True)
    try:
        dedicated.set_auto_renew(acc, p.vendor_id, True)
    except dedicated.DedicatedError as exc:
        return _fail(db, order, f"auto renew: {exc}", refund=True)
    p.renew_pending += 1
    order.proxy_id = p.id
    db.commit()
    _done(db, order, p)


def _fulfill_traffic(db: Session, order: StoreOrder, params: dict) -> None:
    acc = pick_traffic_account(db, params["type"], params["gb"])
    if acc is None:
        return _fail(db, order, "vendor balance too low", refund=True)
    p = StoreProxy(license_key=order.license_key, kind="traffic", vendor="traffic", account=acc.fp,
                   country_code=params["country"], country_id=params["country_id"],
                   state=params.get("state"), state_id=params.get("state_id"),
                   city=params.get("city"), city_id=params.get("city_id"),
                   ptype=params["type"], rotation=params["rotation"], ttl=params.get("ttl"),
                   gb_total=params["gb"], status="provisioning")
    db.add(p)
    db.commit()
    order.proxy_id = p.id
    db.commit()
    try:
        port = traffic.create_port(acc, p.country_code, p.state, p.city, p.ptype, p.rotation, p.ttl, p.gb_total)
    except traffic.TrafficError as exc:
        p.status = "failed"
        db.commit()
        return _fail(db, order, f"create: {exc}", refund=True)
    p.vendor_id = str(port.get("id"))
    order.vendor_order_id = p.vendor_id
    order.cost_usd = round((acc.cost(p.ptype) or 0) * p.gb_total, 4)
    p.host = str(port.get("server") or "")
    p.port = _int(port.get("port"), 0)
    p.login = str(port.get("login") or "")
    p.password = str(port.get("password") or "")
    p.state_id = port.get("state_id") or p.state_id
    p.city_id = port.get("city_id") or p.city_id
    db.commit()
    # Stays "working" until the probe through the new port succeeds.


def _fulfill_topup(db: Session, order: StoreOrder, params: dict) -> None:
    p = db.get(StoreProxy, params["proxy_id"])
    acc = traffic.account_by_fp(p.account) if p else None
    if p is None or acc is None or not p.vendor_id:
        return _fail(db, order, "proxy or vendor account missing", refund=True)
    new_total = p.gb_total + int(params["gb"])
    if pick_traffic_account(db, p.ptype, int(params["gb"]), p.account) is None:
        return _fail(db, order, "vendor balance too low", refund=True)
    order.cost_usd = round((acc.cost(p.ptype) or 0) * int(params["gb"]), 4)
    try:
        traffic.update_port(acc, p.vendor_id, p.country_id, p.state_id, p.city_id, p.ptype, p.rotation or "static",
                       p.ttl, new_total)
        if p.status == "exhausted":
            traffic.unarchive(acc, p.vendor_id)
    except traffic.TrafficError as exc:
        return _fail(db, order, f"top up: {exc}", refund=True)
    p.gb_total = new_total
    if p.status == "exhausted":
        p.status = "active"
    order.proxy_id = p.id
    db.commit()
    _done(db, order, p)


def probe(p: StoreProxy) -> bool:
    """One HTTP request through the proxy."""
    if not p.host or not p.port:
        return False
    url = f"http://{quote(p.login, safe='')}:{quote(p.password, safe='')}@{p.host}:{p.port}"
    try:
        with httpx.Client(proxy=url, timeout=15) as client:
            r = client.get(PROBE_URL)
        return r.status_code == 200 and r.json().get("status") == "success"
    except Exception:  # noqa: BLE001
        return False


def advance_working(db: Session, order: StoreOrder) -> None:
    """Finish orders that wait for the vendor (dedicated purchase or a new port warming up)."""
    p = db.get(StoreProxy, order.proxy_id) if order.proxy_id else None
    if p is None:
        return
    age = utcnow() - from_db(order.paid_at or order.created_at)
    if order.product in DEDICATED_KINDS:
        if not order.vendor_order_id:
            return
        acc = dedicated.account_by_fp(p.account)
        try:
            item = dedicated.find_order(acc, order.vendor_order_id) if acc else None
        except dedicated.DedicatedError as exc:
            logger.warning("store: dedicated order %s lookup failed: %s", order.id, exc)
            return
        st = (item or {}).get("order_status")
        if st == "success" and item.get("connection_host"):
            p.host = str(item.get("connection_host"))
            p.port = _int(item.get("connection_port"), 0)
            p.login = str(item.get("connection_login") or "")
            p.password = str(item.get("connection_password") or "")
            p.expires_at = to_db(_parse_dt(item.get("access_expires_at")))
            p.status = "active"
            p.ready_at = to_db(utcnow())
            db.commit()
            return _done(db, order, p)
        if st == "canceled":
            params = json.loads(order.params or "{}")
            days = _term_days(p.kind, params)
            used = _used_product.pop(order.id, None)
            if used:
                _bad_products[used] = time.time() + BAD_PRODUCT_SEC
            retried = (order.fulfill_error or "").startswith("retry")
            alt = None
            if not retried and used:
                try:
                    alt = _vendor_item(p.kind, p.country_code, days, exclude=(used,))
                except dedicated.DedicatedError:
                    alt = None
            if alt is not None and dedicated.balance(acc) >= dedicated.product_price(alt):
                try:
                    new_order = dedicated.buy(acc, alt["id"])
                except dedicated.DedicatedError as exc:
                    if exc.sent:
                        p.status = "failed"
                        db.commit()
                        return _manual(db, order, f"retry outcome unknown: {exc}")
                    alt = None
                else:
                    p.vendor_id = new_order
                    order.vendor_order_id = new_order
                    order.fulfill_error = f"retry: vendor canceled {used}, bought {alt['id']}"[:256]
                    _used_product[order.id] = str(alt["id"])
                    db.commit()
                    logger.warning("store order %s: vendor canceled %s, retrying with %s", order.id, used, alt["id"])
                    notify.send_admin(f"🟨 Магазин прокси: поставщик отменил покупку, пробую другой товар" + chr(10) + f"Товар: {_product_title(order)}" + chr(10) + f"Заказ: S{order.id}")
                    return
            _cooldown[(p.kind, p.country_code)] = time.time() + VENDOR_COOLDOWN_SEC
            p.status = "failed"
            db.commit()
            notify.send_admin(f"⛔ Магазин прокси: {p.kind.upper()} {p.country_code} снят с продажи на {VENDOR_COOLDOWN_SEC // 60} мин, "
                              f"поставщик отменяет покупки (товар {used or '?'}). Проверьте наличие у поставщика.")
            return _fail(db, order, "vendor canceled the purchase", refund=True)
        if st == "needs_investigation" or age > DEDICATED_GIVE_UP:
            return _manual(db, order, f"vendor status {st or 'not found'} after {int(age.total_seconds())} s")
        return
    if order.product == "traffic":
        if probe(p):
            p.status = "active"
            p.ready_at = to_db(utcnow())
            db.commit()
            return _done(db, order, p)
        if age > PROBE_GIVE_UP:
            acc = traffic.account_by_fp(p.account)
            try:
                if acc and p.vendor_id:
                    traffic.delete(acc, p.vendor_id)
            except traffic.TrafficError as exc:
                logger.warning("store: delete of dead port %s failed: %s", p.vendor_id, exc)
            p.status = "failed"
            db.commit()
            return _fail(db, order, "new port does not answer", refund=True)


def _parse_dt(value):
    if not value:
        return None
    from datetime import datetime
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


# ----------------------------------------------------------------------------
# Usage and term sync
# ----------------------------------------------------------------------------

def sync_traffic(db: Session, p: StoreProxy) -> None:
    acc = traffic.account_by_fp(p.account)
    if acc is None or not p.vendor_id:
        return
    raw = traffic.port_traffic(acc, p.vendor_id)
    # Accumulate so a counter reset at the vendor never gives free traffic.
    delta = raw - p.bytes_raw if raw >= p.bytes_raw else raw
    p.bytes_raw = raw
    p.bytes_used += max(delta, 0)
    p.synced_at = to_db(utcnow())
    if p.status == "active" and p.bytes_used >= p.gb_total * traffic.BYTES_PER_GB:
        traffic.archive(acc, p.vendor_id)
        p.status = "exhausted"
        logger.info("store proxy %s exhausted, port archived", p.id)
    db.commit()


def sync_dc(db: Session, p: StoreProxy) -> None:
    acc = dedicated.account_by_fp(p.account)
    if acc is None or not p.vendor_id:
        return
    expires = from_db(p.expires_at)
    now = utcnow()
    near = expires is not None and expires - now < timedelta(days=2)
    if p.renew_pending > 0 or near:
        item = dedicated.find_order(acc, p.vendor_id)
        if item:
            new_exp = _parse_dt(item.get("access_expires_at"))
            if new_exp and expires and new_exp > expires + timedelta(days=1) and p.renew_pending > 0:
                p.renew_pending -= 1
                if p.renew_pending == 0:
                    dedicated.set_auto_renew(acc, p.vendor_id, False)
            if new_exp:
                p.expires_at = to_db(new_exp)
            if str(item.get("system_status")) == "deleted":
                p.status = "expired"
    expires = from_db(p.expires_at)
    if expires and expires <= now and p.renew_pending == 0:
        p.status = "expired"
    p.synced_at = to_db(now)
    db.commit()


_last: dict[str, float] = {}


def _notify_once(key: str, text: str, every_sec: int = 6 * 3600) -> None:
    now = time.time()
    if now - _last.get("n:" + key, 0) < every_sec:
        return
    _last["n:" + key] = now
    logger.info("admin notify: %s", text.replace(chr(10), " | "))
    notify.send_admin(text)


def tick(db: Session) -> None:
    """One worker pass. Safe to run often."""
    now = utcnow()
    cutoff = to_db(now - PAYMENT_MAX_AGE)
    recheck = to_db(now - timedelta(seconds=15))
    late_cutoff = to_db(now - LATE_CRYPTO_AGE)
    for order in db.scalars(select(StoreOrder).where(
            or_(and_(StoreOrder.status == "pending", StoreOrder.created_at >= cutoff),
                and_(StoreOrder.status == "canceled", StoreOrder.fail_reason == "expired",
                     StoreOrder.method != "yookassa", StoreOrder.created_at >= late_cutoff)))).all():
        if order.checked_at is None or order.checked_at <= recheck:
            check_payment(db, order)
    for order in db.scalars(select(StoreOrder).where(StoreOrder.status == "paid",
                                                     StoreOrder.fulfill == "queued")).all():
        fulfill(db, order)
    for order in db.scalars(select(StoreOrder).where(StoreOrder.status == "paid",
                                                     StoreOrder.fulfill == "working")).all():
        try:
            advance_working(db, order)
        except Exception as exc:  # noqa: BLE001
            db.rollback()
            logger.warning("store: advance %s failed: %s", order.id, exc)

    if time.time() - _last.get("sync", 0) >= SYNC_EVERY_SEC:
        _last["sync"] = time.time()
        for p in db.scalars(select(StoreProxy).where(StoreProxy.status.in_(("active", "exhausted")))).all():
            try:
                if p.kind == "traffic":
                    sync_traffic(db, p)
                elif p.kind in DEDICATED_KINDS and p.status == "active":
                    sync_dc(db, p)
            except (traffic.TrafficError, dedicated.DedicatedError) as exc:
                db.rollback()
                logger.warning("store: sync proxy %s failed: %s", p.id, exc)
            time.sleep(0.3)


def worker(stop) -> None:
    from .. import db as dbmod
    while not stop.wait(5):
        if not settings.STORE_ENABLED:
            continue
        try:
            with dbmod.SessionLocal() as session:
                tick(session)
        except Exception as exc:  # noqa: BLE001
            logger.warning("store worker cycle failed: %s", exc)


# ----------------------------------------------------------------------------
# Client views
# ----------------------------------------------------------------------------

def _product_title(order: StoreOrder) -> str:
    return _product_title_raw(order.product, json.loads(order.params or "{}"))


def _product_title_raw(product: str, params: dict) -> str:
    if product == "dc":
        return f"выделенный прокси {params.get('country', '')} на {_int(params.get('months'), 1)} мес."
    if product == "isp":
        return f"статичный резидентский IP {params.get('country', '')} на {params.get('months', 1)} мес."
    if product == "dc_renew":
        return "продление выделенного прокси"
    if product == "traffic":
        geo = " / ".join(x for x in (params.get("country"), params.get("state"), params.get("city")) if x)
        return f"прокси {params.get('type')} {geo}, {params.get('gb')} ГБ, ротация {params.get('rotation')}"
    return f"докупка трафика {params.get('gb')} ГБ"


def proxy_view(p: StoreProxy) -> dict:
    ready = p.status in ("active", "exhausted", "expired")
    expires = from_db(p.expires_at)
    view = {
        "id": p.id,
        "kind": p.kind,
        "status": p.status,
        "type": p.ptype,
        "country": country_info(p.country_code),
        "state": p.state,
        "city": p.city,
        "rotation": p.rotation,
        "ttl": p.ttl,
        "gb_total": p.gb_total if p.kind == "traffic" else None,
        "gb_used": round(p.bytes_used / traffic.BYTES_PER_GB, 3) if p.kind == "traffic" else None,
        "expires_at": iso_z(p.expires_at),
        "renew_pending": p.renew_pending > 0,
        "can_renew": p.kind in DEDICATED_KINDS and p.status == "active" and p.renew_pending == 0
        and bool(expires and expires > utcnow() + timedelta(minutes=30)),
        "can_topup": p.kind == "traffic" and p.status in ("active", "exhausted"),
        "can_refresh_ip": p.kind == "traffic" and p.status == "active",
        "created_at": iso_z(p.created_at),
        "host": p.host if ready else "",
        "port": p.port if ready else 0,
        "login": p.login if ready else "",
        "password": p.password if ready else "",
    }
    return view


def order_view(db: Session, order: StoreOrder) -> dict:
    state = order.status
    if order.status == "paid":
        state = {"queued": "processing", "working": "processing", "done": "done",
                 "failed": "failed", "manual": "processing"}.get(order.fulfill, "processing")
    p = db.get(StoreProxy, order.proxy_id) if order.proxy_id else None
    return {
        "token": order.token,
        "product": order.product,
        "amount_rub": order.amount_rub,
        "state": state,
        "refunded": order.refunded,
        "proxy": proxy_view(p) if p and state == "done" else None,
    }


def list_proxies(db: Session, lic: License) -> list[dict]:
    rows = db.scalars(select(StoreProxy).where(StoreProxy.license_key == lic.key,
                                               StoreProxy.status.in_(("provisioning", "active",
                                                                      "exhausted", "expired")))
                      .order_by(StoreProxy.id.desc())).all()
    return [proxy_view(p) for p in rows]


def refresh_ip(db: Session, lic: License, proxy_id) -> None:
    p = _own_proxy(db, lic, proxy_id)
    if p.kind != "traffic" or p.status != "active" or not p.vendor_id:
        raise ApiError(409, "cannot_refresh")
    key = f"refresh:{p.id}"
    if time.time() - _last.get(key, 0) < 30:
        raise ApiError(429, "too_often")
    _last[key] = time.time()
    acc = traffic.account_by_fp(p.account)
    try:
        traffic.refresh_ip(acc, p.vendor_id)
    except (traffic.TrafficError, AttributeError):
        raise ApiError(502, "vendor_error")
