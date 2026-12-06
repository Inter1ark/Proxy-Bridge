"""In-app proxy store endpoints. The app authenticates with its license key and device id."""

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..errors import ApiError
from ..models import ProviderEvent, StoreOrder, StoreQuote
from ..store import service

router = APIRouter(prefix="/api/store", tags=["store"])


class Auth(BaseModel):
    key: str = ""
    hwid: str = ""
    # Website buyers: secret cabinet token instead of a license key.
    cabinet: str = ""


class GeoRequest(Auth):
    country_id: int = 0
    state_id: int = 0


class AvailabilityRequest(Auth):
    country: str = ""
    type: str = ""


class OrderRequest(Auth):
    product: str = ""
    params: dict = Field(default_factory=dict)
    method: str = ""


class TokenRequest(Auth):
    token: str = ""


class ProxyRequest(Auth):
    proxy_id: int = 0


class ProviderEventRequest(Auth):
    provider: str = ""
    event: str = ""
    balance: float | None = None
    currency: str = ""
    tariff: str = ""
    proxies: int | None = None
    app_version: str = ""


def log_quote(db: Session, lic, product: str, params: dict, amount: int | None, error: str | None,
              source: str = "app") -> None:
    """Keep every price calculation: the admin sees purchase attempts that never became orders."""
    try:
        import json
        db.add(StoreQuote(license_key=lic.key, product=product[:16], params=json.dumps(params or {}, ensure_ascii=False)[:1024],
                          amount_rub=amount, error=(error or None), source=source))
        db.commit()
    except Exception:  # noqa: BLE001
        db.rollback()


@router.post("/catalog")
def catalog(req: Auth, db: Session = Depends(get_db)):
    service.auth(db, req.key, req.hwid, req.cabinet)
    return {"ok": True, **service.catalog()}


@router.post("/states")
def states(req: GeoRequest, db: Session = Depends(get_db)):
    service.auth(db, req.key, req.hwid, req.cabinet)
    return {"ok": True, "states": service.states(req.country_id)}


@router.post("/cities")
def cities(req: GeoRequest, db: Session = Depends(get_db)):
    service.auth(db, req.key, req.hwid, req.cabinet)
    if not req.state_id:
        raise ApiError(400, "bad_request")
    return {"ok": True, "cities": service.cities(req.country_id, req.state_id)}


@router.post("/availability")
def availability(req: AvailabilityRequest, db: Session = Depends(get_db)):
    service.auth(db, req.key, req.hwid, req.cabinet)
    return {"ok": True, "available": service.availability(req.country, req.type)}


@router.post("/quote")
def quote(req: OrderRequest, db: Session = Depends(get_db)):
    lic = service.auth(db, req.key, req.hwid, req.cabinet)
    source = "web" if req.cabinet else "app"
    try:
        _, amount, _ = service.validate(db, lic, req.product, req.params)
    except ApiError as exc:
        log_quote(db, lic, req.product, req.params, None, exc.code, source)
        raise
    log_quote(db, lic, req.product, req.params, amount, None, source)
    return {"ok": True, "amount_rub": amount}


@router.post("/provider-event")
def provider_event(req: ProviderEventRequest, db: Session = Depends(get_db)):
    """The app reports what the user does in the proxy-providers section (statistics for the admin)."""
    lic = service.auth(db, req.key, req.hwid)
    if req.event not in ("open", "connect", "cabinet", "disconnect") or req.provider not in ("", "asocks", "proxyline"):
        raise ApiError(400, "bad_request")
    db.add(ProviderEvent(license_key=lic.key, provider=req.provider, event=req.event, balance=req.balance,
                         currency=(req.currency or None)[:8] if req.currency else None, tariff=(req.tariff or "")[:64] or None,
                         proxies=req.proxies, app_version=(req.app_version or "")[:32] or None))
    db.commit()
    return {"ok": True}


@router.post("/order")
def create_order(req: OrderRequest, db: Session = Depends(get_db)):
    lic = service.auth(db, req.key, req.hwid, req.cabinet)
    try:
        order = service.create_order(db, lic, req.product, req.params, req.method)
    except ApiError as exc:
        # a refused order (no vendor capacity, sold out, bad params) stays visible in the admin's purchase attempts
        db.rollback()
        log_quote(db, lic, req.product, req.params or {}, None, f"order:{exc.code}", source="order")
        raise
    return {"ok": True, "token": order.token, "pay_url": order.pay_url, "amount_rub": order.amount_rub}


@router.post("/order/status")
def order_status(req: TokenRequest, db: Session = Depends(get_db)):
    lic = service.auth(db, req.key, req.hwid, req.cabinet)
    order = db.scalar(select(StoreOrder).where(StoreOrder.token == req.token))
    if order is None or order.license_key != lic.key:
        raise ApiError(404, "not_found")
    service.check_payment(db, order)
    return {"ok": True, **service.order_view(db, order)}


@router.post("/proxies")
def proxies(req: Auth, db: Session = Depends(get_db)):
    lic = service.auth(db, req.key, req.hwid, req.cabinet)
    return {"ok": True, "proxies": service.list_proxies(db, lic)}


@router.post("/proxy/refresh-ip")
def refresh_ip(req: ProxyRequest, db: Session = Depends(get_db)):
    lic = service.auth(db, req.key, req.hwid, req.cabinet)
    service.refresh_ip(db, lic, req.proxy_id)
    return {"ok": True}
