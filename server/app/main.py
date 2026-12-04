"""FastAPI application factory.

Run locally: uvicorn app.main:app --reload --port 8080
"""

import logging
import threading
import time
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from . import db
from .config import SERVER_DIR, settings
from .errors import ApiError
from . import geoip, reminders
from . import tools as tool_log
from . import stars as stars_sales
from . import tgbot
from .routers import admin, checkout, license, stars, store, tools, webhook
from .store import service as store_service
from .models import Order
from .orders import CRYPTO_METHODS, backfill_provider_details, check_order_with_provider  # noqa: F401

logger = logging.getLogger("proxybridge")

SITE_DIR = SERVER_DIR.parent / "site"
ADMIN_UI_DIR = Path(__file__).resolve().parent / "admin_ui"
ADMIN_UI_HEADERS = {"X-Robots-Tag": "noindex, nofollow", "Cache-Control": "no-store"}


POLL_INTERVAL_SEC = 60
POLL_MAX_AGE_HOURS = 24 * 7
LATE_CRYPTO_HOURS = 6  # expired CryptoBot orders are watched this long for a late payment


def pending_order_poller(stop: threading.Event) -> None:
    """Re-checks pending orders with the provider so a webhook is optional.

    YooKassa and CryptoBot orders whose payment was created less than
    POLL_MAX_AGE_HOURS ago are re-checked every POLL_INTERVAL_SEC seconds.
    A paid order gets its key issued exactly once (mark_order_paid is idempotent).
    """
    while not stop.wait(POLL_INTERVAL_SEC):
        try:
            cutoff = datetime.utcnow() - timedelta(hours=POLL_MAX_AGE_HOURS)
            with db.SessionLocal() as session:
                stars_sales.expire_stale(session)
                pending = (session.query(Order)
                           .filter(Order.status == "pending",
                                   Order.method != "stars",  # paid through the bot webhook only
                                   Order.provider_payment_id.isnot(None),
                                   Order.created_at >= cutoff)
                           .all())
                late_cutoff = datetime.utcnow() - timedelta(hours=LATE_CRYPTO_HOURS)
                pending += (session.query(Order)
                            .filter(Order.method.in_(CRYPTO_METHODS),
                                    Order.status == "canceled",
                                    Order.fail_reason == "expired",
                                    Order.provider_payment_id.isnot(None),
                                    Order.created_at >= late_cutoff)
                            .all())
                for order in pending:
                    try:
                        check_order_with_provider(session, order)
                    except Exception as exc:  # noqa: BLE001
                        logger.warning("poller: order %s check failed: %s", order.id, exc)
        except Exception as exc:  # noqa: BLE001
            logger.warning("poller: cycle failed: %s", exc)


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init_db()
    if not settings.ADMIN_TOKEN:
        logger.warning("ADMIN_TOKEN is not set: admin endpoints are disabled")
    stop = threading.Event()
    thread = threading.Thread(target=pending_order_poller, args=(stop,), name="order-poller", daemon=True)
    thread.start()
    store_thread = threading.Thread(target=store_service.worker, args=(stop,), name="store-worker", daemon=True)
    store_thread.start()
    threading.Thread(target=tool_log.retention_worker, args=(stop,), name="tool-log-purge", daemon=True).start()
    if settings.GEOIP_UPDATE:
        threading.Thread(target=geoip.updater, args=(stop,), name="geoip-update", daemon=True).start()
    if settings.REMINDERS_ENABLED:
        threading.Thread(target=reminders.worker, args=(stop,), name="license-letters", daemon=True).start()
    if settings.STARS_BOT_TOKEN:
        threading.Thread(target=tgbot.poller, args=(stop,), name="telegram-bot", daemon=True).start()
    yield
    stop.set()


def create_app() -> FastAPI:
    logging.basicConfig(level=getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO),
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    # httpx logs every request URL at INFO, and some vendor APIs take the key in the query string.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    app = FastAPI(title="ProxyBridge API", docs_url=None, redoc_url=None, lifespan=lifespan)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[settings.BASE_URL],
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type", "X-Admin-Token"],
    )

    @app.exception_handler(ApiError)
    async def api_error_handler(request: Request, exc: ApiError):
        return JSONResponse({"ok": False, "error": exc.code}, status_code=exc.status_code)

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(request: Request, exc: RequestValidationError):
        return JSONResponse({"ok": False, "error": "bad_request"}, status_code=400)

    @app.get("/api/health")
    def health():
        return {"ok": True}

    app.include_router(license.router)
    app.include_router(checkout.router)
    app.include_router(webhook.router)
    app.include_router(stars.router)
    app.include_router(admin.router)
    app.include_router(store.router)
    app.include_router(tools.router)

    # Web admin panel: a single self-contained page. Registered before the static mount.
    @app.middleware("http")
    async def slash_redirect(request: Request, call_next):
        # /page -> /page/ with a permanent redirect when the site has /page/index.html
        path = request.url.path
        if (request.method in ("GET", "HEAD") and not path.endswith("/") and "." not in path.rsplit("/", 1)[-1]
                and not path.startswith(("/api/", "/admin", "/webhook/")) and SITE_DIR.is_dir()):
            if (SITE_DIR / path.lstrip("/") / "index.html").is_file():
                q = request.url.query
                return RedirectResponse(path + "/" + ("?" + q if q else ""), status_code=301)
        return await call_next(request)

    @app.get("/index.html", include_in_schema=False)
    def index_html_redirect(request: Request):
        # one canonical URL for the home page
        q = request.url.query
        return RedirectResponse("/" + ("?" + q if q else ""), status_code=301)

    @app.get("/admin", include_in_schema=False)
    @app.get("/admin/", include_in_schema=False)
    def admin_ui():
        return FileResponse(ADMIN_UI_DIR / "index.html", media_type="text/html; charset=utf-8",
                            headers=ADMIN_UI_HEADERS)

    @app.get("/admin/assets/{path:path}", include_in_schema=False)
    def admin_ui_asset(path: str):
        base = (ADMIN_UI_DIR / "assets").resolve()
        target = (base / path).resolve()
        if base not in target.parents or not target.is_file():
            return JSONResponse({"ok": False, "error": "not_found"}, status_code=404,
                                headers=ADMIN_UI_HEADERS)
        return FileResponse(target, headers=ADMIN_UI_HEADERS)

    # Auto-update manifest read by the desktop app: always revalidated, never served stale.
    @app.get("/update/latest.json", include_in_schema=False)
    def update_manifest():
        path = SITE_DIR / "update" / "latest.json"
        if not path.is_file():
            return JSONResponse({"ok": False, "error": "not_found"}, status_code=404,
                                headers={"Cache-Control": "no-cache"})
        return FileResponse(path, media_type="application/json",
                            headers={"Cache-Control": "no-cache"})

    # Static site mounted last so API routes always win.
    if SITE_DIR.is_dir():
        app.mount("/", StaticFiles(directory=str(SITE_DIR), html=True), name="site")
    else:
        logger.warning("Site directory %s not found; static files are not served", SITE_DIR)
    return app


app = create_app()
