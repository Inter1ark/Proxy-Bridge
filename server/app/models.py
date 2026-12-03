"""ORM models: Order, License, Device.

Datetimes are stored as naive UTC (SQLite has no timezone support) and
converted to timezone-aware UTC values by the helpers below.
"""

from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .config import settings
from .db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def to_db(dt: datetime | None) -> datetime | None:
    """Aware datetime -> naive UTC for storage."""
    if dt is None:
        return None
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def from_db(dt: datetime | None) -> datetime | None:
    """Naive UTC from storage -> aware UTC."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def iso_z(dt: datetime | None) -> str | None:
    dt = from_db(dt)
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ") if dt else None


def _now_db() -> datetime:
    return to_db(utcnow())


class Order(Base):
    __tablename__ = "orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    token: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    plan_id: Mapped[str] = mapped_column(String(32), nullable=False)
    email: Mapped[str] = mapped_column(String(254), nullable=False)
    method: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    amount_rub: Mapped[int] = mapped_column(Integer, nullable=False)
    amount_stars: Mapped[int | None] = mapped_column(Integer, nullable=True)  # Telegram Stars orders only
    provider_payment_id: Mapped[str | None] = mapped_column(String(128), index=True, nullable=True)
    key: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=_now_db)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Filled from the provider on every check (see orders.check_order_with_provider).
    fail_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    pay_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    income_rub: Mapped[float | None] = mapped_column(Float, nullable=True)
    checked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Set when the order extends an existing key instead of issuing a new one.
    renew_key: Mapped[str | None] = mapped_column(String(32), index=True, nullable=True)
    # How many devices the paid plan covers (new key or renewal); NULL on orders made before 2026-11-24.
    devices: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Set when the order only adds device slots to renew_key (no new key, no new term).
    add_devices: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Telegram chat the order was made from in the bot: the key is sent there after the payment.
    tg_chat_id: Mapped[int | None] = mapped_column(Integer, index=True, nullable=True)

    license: Mapped["License | None"] = relationship(back_populates="order", uselist=False)


class License(Base):
    __tablename__ = "licenses"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    key: Mapped[str] = mapped_column(String(32), unique=True, index=True, nullable=False)
    plan_id: Mapped[str] = mapped_column(String(32), nullable=False)
    email: Mapped[str | None] = mapped_column(String(254), nullable=True)
    issued_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=_now_db)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    revoked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    source: Mapped[str] = mapped_column(String(16), nullable=False, default="order")
    # One license per order: the unique constraint makes "mark paid" idempotent at DB level.
    order_id: Mapped[int | None] = mapped_column(ForeignKey("orders.id"), unique=True, nullable=True)
    # Device slots bought on top of the standard MAX_DEVICES (see License.max_devices).
    extra_devices: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")

    order: Mapped["Order | None"] = relationship(back_populates="license")
    devices: Mapped[list["Device"]] = relationship(back_populates="license", cascade="all, delete-orphan")

    def max_devices(self) -> int:
        """How many devices this key may be active on at once."""
        return settings.MAX_DEVICES + max(0, self.extra_devices or 0)

    def is_expired(self, now: datetime | None = None) -> bool:
        if self.expires_at is None:
            return False
        now = now or utcnow()
        return from_db(self.expires_at) <= now


class LicenseMail(Base):
    """A reminder or help message already sent for a license, so each one goes out once.

    period is the license end date the reminder was about (ISO), so a renewed key gets
    reminders again for its new end date; "" for messages sent once per license.
    """

    __tablename__ = "license_mails"
    __table_args__ = (UniqueConstraint("license_id", "kind", "period", name="uq_license_mail"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    license_id: Mapped[int] = mapped_column(ForeignKey("licenses.id"), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)       # before3 | before1 | help
    period: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    channel: Mapped[str] = mapped_column(String(16), nullable=False, default="email")  # email | telegram | skipped
    sent_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=_now_db)


class ToolEvent(Base):
    """One use of a site tool (proxy checker, IP check), for the admin statistics.

    Holds the outcome only: no proxy host, login or password, and the visitor is a daily hash.
    """

    __tablename__ = "tool_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=_now_db, index=True)
    tool: Mapped[str] = mapped_column(String(16), nullable=False, index=True)   # proxy | ip | ip_report
    visitor: Mapped[str] = mapped_column(String(16), nullable=False, default="")
    ok: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    code: Mapped[str | None] = mapped_column(String(24), nullable=True)          # error code of a failed check
    ptype: Mapped[str | None] = mapped_column(String(8), nullable=True)          # socks5 | http
    country: Mapped[str | None] = mapped_column(String(2), nullable=True)
    ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    udp: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    extra: Mapped[str | None] = mapped_column(String(256), nullable=True)        # JSON with small details
    # The check log for the admin, kept RETENTION_DAYS (tools.purge_old clears ip, target and line after that).
    # target is "login@host:port"; line is the proxy exactly as typed, password included (the owner wants to
    # be able to tell a user what is wrong with the proxy).
    ip: Mapped[str | None] = mapped_column(String(45), nullable=True, index=True)
    target: Mapped[str | None] = mapped_column(String(200), nullable=True)
    line: Mapped[str | None] = mapped_column(String(300), nullable=True)
    exit_ip: Mapped[str | None] = mapped_column(String(45), nullable=True)
    score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    kind: Mapped[str | None] = mapped_column(String(12), nullable=True)


class AdminIp(Base):
    """Addresses the admin panel was used from: their tool checks count as test ones."""

    __tablename__ = "admin_ips"

    ip: Mapped[str] = mapped_column(String(45), primary_key=True)
    last_seen: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=_now_db)


class StoreProxy(Base):
    """A proxy bought in the app. Vendor details stay on the server and are never sent to the client."""

    __tablename__ = "store_proxies"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    license_key: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)          # dc | traffic
    vendor: Mapped[str] = mapped_column(String(8), nullable=False)          # dedicated | traffic
    account: Mapped[str] = mapped_column(String(16), nullable=False)        # fingerprint of the vendor key
    vendor_id: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="provisioning")
    host: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    port: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    login: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    password: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    country_code: Mapped[str] = mapped_column(String(2), nullable=False, default="")
    country_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    state: Mapped[str | None] = mapped_column(String(128), nullable=True)
    state_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    city: Mapped[str | None] = mapped_column(String(128), nullable=True)
    city_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ptype: Mapped[str] = mapped_column(String(16), nullable=False, default="datacenter")
    rotation: Mapped[str | None] = mapped_column(String(16), nullable=True)  # static | interval | request
    ttl: Mapped[int | None] = mapped_column(Integer, nullable=True)
    gb_total: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    bytes_used: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # Last raw counter seen at the vendor, to accumulate usage even if the vendor counter resets.
    bytes_raw: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    renew_pending: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=_now_db)
    ready_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    synced_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class StoreOrder(Base):
    """Payment for a store product: a new proxy, a renewal or a traffic top-up."""

    __tablename__ = "store_orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    token: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    license_key: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    product: Mapped[str] = mapped_column(String(16), nullable=False)        # dc | dc_renew | traffic | topup
    params: Mapped[str] = mapped_column(String(1024), nullable=False, default="{}")
    amount_rub: Mapped[int] = mapped_column(Integer, nullable=False)
    cost_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    method: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")  # pending | paid | canceled
    provider_payment_id: Mapped[str | None] = mapped_column(String(128), index=True, nullable=True)
    pay_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    income_rub: Mapped[float | None] = mapped_column(Float, nullable=True)
    fail_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=_now_db)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    checked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Fulfillment after payment: "" -> queued -> working -> done | failed | manual
    fulfill: Mapped[str] = mapped_column(String(16), nullable=False, default="")
    fulfill_error: Mapped[str | None] = mapped_column(String(256), nullable=True)
    vendor_order_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    proxy_id: Mapped[int | None] = mapped_column(ForeignKey("store_proxies.id"), nullable=True)
    refunded: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    fulfilled_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Telegram chat the order was made from in the bot: the proxy is sent there once it is ready.
    tg_chat_id: Mapped[int | None] = mapped_column(Integer, index=True, nullable=True)


class StoreQuote(Base):
    """A price calculation in the store (app, site or bot): a purchase attempt that may not become an order."""

    __tablename__ = "store_quotes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=_now_db, index=True)
    license_key: Mapped[str] = mapped_column(String(40), index=True, nullable=False)
    product: Mapped[str] = mapped_column(String(16), nullable=False)
    params: Mapped[str] = mapped_column(String(1024), nullable=False, default="{}")
    amount_rub: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error: Mapped[str | None] = mapped_column(String(32), nullable=True)   # why the quote failed, if it did
    source: Mapped[str] = mapped_column(String(8), nullable=False, default="app")  # app | web | bot


class ProviderEvent(Base):
    """What a licensed user does in the app's proxy-providers section (ASocks, ProxyLine):
    opened it, connected an API key, opened the cabinet. The balance is what the provider reported."""

    __tablename__ = "provider_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=_now_db, index=True)
    license_key: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    provider: Mapped[str] = mapped_column(String(16), nullable=False)      # asocks | proxyline | "" for "open"
    event: Mapped[str] = mapped_column(String(16), nullable=False)         # open | connect | cabinet | disconnect
    balance: Mapped[float | None] = mapped_column(Float, nullable=True)
    currency: Mapped[str | None] = mapped_column(String(8), nullable=True)
    tariff: Mapped[str | None] = mapped_column(String(64), nullable=True)
    proxies: Mapped[int | None] = mapped_column(Integer, nullable=True)    # ports in the provider cabinet
    app_version: Mapped[str | None] = mapped_column(String(32), nullable=True)


class TgUser(Base):
    """A person who opened the sales bot. Holds the language, the website cabinet token the bot buys
    proxies into, the key the person linked, and the small state of a multi-step dialog."""

    __tablename__ = "tg_users"

    chat_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    username: Mapped[str | None] = mapped_column(String(64), nullable=True)
    first_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    lang: Mapped[str] = mapped_column(String(2), nullable=False, default="ru")
    # "W-" + 30 chars, the same token the website store uses: /kupit-proksi/#c=<token> opens the proxies
    cabinet: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    license_key: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    email: Mapped[str | None] = mapped_column(String(254), nullable=True)
    # the /start parameter of the first visit (Telegram Ads campaign and other links)
    source: Mapped[str | None] = mapped_column(String(64), nullable=True)
    state: Mapped[str] = mapped_column(String(2048), nullable=False, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=_now_db)
    last_seen: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=_now_db)
    blocked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class Device(Base):
    __tablename__ = "devices"
    __table_args__ = (UniqueConstraint("license_id", "hwid", name="uq_device_license_hwid"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    license_id: Mapped[int] = mapped_column(ForeignKey("licenses.id"), nullable=False, index=True)
    hwid: Mapped[str] = mapped_column(String(64), nullable=False)
    app_version: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    # windows | macos | android | ios, "" when an old client did not say
    platform: Mapped[str | None] = mapped_column(String(16), nullable=True, default="")
    os_version: Mapped[str | None] = mapped_column(String(64), nullable=True, default="")
    device_model: Mapped[str | None] = mapped_column(String(64), nullable=True, default="")
    activated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=_now_db)
    last_seen: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=_now_db)

    license: Mapped["License"] = relationship(back_populates="devices")
