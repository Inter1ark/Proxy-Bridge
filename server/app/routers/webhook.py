"""Payment webhooks: YooKassa (payment.succeeded) and xRocket (invoice events).

The body is never trusted: only object.id is taken from it, the payment is
re-fetched from the YooKassa API, and the order is marked paid only when the
API says status == succeeded and the amount equals the plan price.
"""

import json
import logging

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..models import Order, StoreOrder
from ..orders import apply_yookassa_payment, check_order_with_provider
from ..providers import xrocket, yookassa
from ..store import service as store_service

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/webhook", tags=["webhook"])


@router.post("/yookassa")
async def yookassa_webhook(request: Request, db: Session = Depends(get_db)):
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"ok": False, "error": "bad_request"}, status_code=400)
    if not isinstance(body, dict):
        return JSONResponse({"ok": False, "error": "bad_request"}, status_code=400)

    event = body.get("event")
    payment_id = (body.get("object") or {}).get("id") if isinstance(body.get("object"), dict) else None
    logger.info("YooKassa webhook event=%s payment_id=%s", event, payment_id)
    if event != "payment.succeeded":
        return {"ok": True}
    if not payment_id or not isinstance(payment_id, str):
        return JSONResponse({"ok": False, "error": "bad_request"}, status_code=400)

    try:
        payment = yookassa.get_payment(payment_id)
    except yookassa.YooKassaError as exc:
        # Non-2xx makes YooKassa retry the notification later.
        logger.error("YooKassa webhook: cannot fetch payment %s: %s", payment_id, exc)
        return JSONResponse({"ok": False, "error": "provider_error"}, status_code=502)

    token = (payment.get("metadata") or {}).get("order_token")
    order = None
    if token:
        order = db.scalar(select(Order).where(Order.token == str(token)))
    if order is None:
        order = db.scalar(select(Order).where(Order.provider_payment_id == payment_id))
    if order is None:
        logger.warning("YooKassa webhook: no order for payment %s", payment_id)
        return {"ok": True}

    apply_yookassa_payment(db, order, payment)
    return {"ok": True}


@router.post("/xrocket")
async def xrocket_webhook(request: Request, db: Session = Depends(get_db)):
    """xRocket sends invoice and payment events here (per-invoice callbackUrl). The body is only used
    to find the order; the status comes from the API through the regular order check, so a forged
    call can at most make the server re-check an order. With XROCKET_WEBHOOK_SECRET set the
    Signature headers are verified as well."""
    raw = await request.body()
    if settings.XROCKET_WEBHOOK_SECRET and not xrocket.verify_signature(
            raw, request.headers.get("Signature-Timestamp"), request.headers.get("Signature")):
        logger.warning("xRocket webhook: bad signature")
        return JSONResponse({"ok": False, "error": "bad_signature"}, status_code=403)
    try:
        body = json.loads(raw)
    except ValueError:
        return JSONResponse({"ok": False, "error": "bad_request"}, status_code=400)
    data = body.get("data") if isinstance(body, dict) and isinstance(body.get("data"), dict) else {}
    invoice = data.get("invoice") if isinstance(data.get("invoice"), dict) else {}
    invoice_id = str(invoice.get("id") or "")
    client_id = str(invoice.get("clientInvoiceId") or "")
    logger.info("xRocket webhook event=%s invoice=%s client=%s", data.get("event"), invoice_id, client_id[:40])
    if not invoice_id and not client_id:
        return JSONResponse({"ok": False, "error": "bad_request"}, status_code=400)

    if client_id.startswith("store:"):
        order = db.scalar(select(StoreOrder).where(StoreOrder.token == client_id[6:]))
        if order is None and invoice_id:
            order = db.scalar(select(StoreOrder).where(StoreOrder.method == "xrocket",
                                                       StoreOrder.provider_payment_id == invoice_id))
        if order is not None:
            store_service.check_payment(db, order)
            return {"ok": True}
    else:
        order = db.scalar(select(Order).where(Order.token == client_id)) if client_id else None
        if order is None and invoice_id:
            order = db.scalar(select(Order).where(Order.method == "xrocket", Order.provider_payment_id == invoice_id))
        if order is not None:
            check_order_with_provider(db, order)
            return {"ok": True}
    logger.warning("xRocket webhook: no order for invoice %s", invoice_id or client_id)
    return {"ok": True}
