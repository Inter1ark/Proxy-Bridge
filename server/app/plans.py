"""Subscription plans (prices in RUB and in Telegram Stars, duration in days, None = lifetime)."""

import math
from dataclasses import dataclass
from datetime import datetime

from .config import settings


@dataclass(frozen=True)
class Plan:
    id: str
    title: str
    price_rub: int
    days: int | None
    price_stars: int = 0  # Telegram Stars (XTR); priced above the RUB price
    title_en: str = ""

    def to_dict(self) -> dict:
        return {"id": self.id, "title": self.title, "price_rub": self.price_rub, "days": self.days,
                "price_stars": self.price_stars}


PLANS: dict[str, Plan] = {
    "month": Plan("month", "1 месяц", 99, 30, 150, "1 month"),
    "3months": Plan("3months", "3 месяца", 249, 90, 375, "3 months"),
    "lifetime": Plan("lifetime", "Навсегда", 699, None, 1000, "Lifetime"),
}


# ---- Devices -------------------------------------------------------------------------------
# A key works on settings.MAX_DEVICES devices (two). Every extra device costs half of the monthly
# price per month: 49.5 RUB, so the tables hold doubled roubles and the total is rounded down
# (3 devices for a month = 99 + 49.5 = 148 RUB). The lifetime plan charges half of its own price once.
MAX_TOTAL_DEVICES = 10
DEVICE_RUB_X2 = {"month": 99, "3months": 297, "lifetime": 699}
DEVICE_STARS = {"month": 75, "3months": 225, "lifetime": 500}
MONTH_RUB_X2 = DEVICE_RUB_X2["month"]
MONTH_STARS = DEVICE_STARS["month"]


def base_devices() -> int:
    return settings.MAX_DEVICES


def valid_devices(devices: object) -> bool:
    return isinstance(devices, int) and not isinstance(devices, bool) and base_devices() <= devices <= MAX_TOTAL_DEVICES


def price_rub(plan: Plan, devices: int | None = None) -> int:
    """Price of the plan for this many devices."""
    extra = max(0, (devices or base_devices()) - base_devices())
    return plan.price_rub + (extra * DEVICE_RUB_X2.get(plan.id, 0)) // 2


def price_stars(plan: Plan, devices: int | None = None) -> int:
    extra = max(0, (devices or base_devices()) - base_devices())
    return plan.price_stars + extra * DEVICE_STARS.get(plan.id, 0)


def months_left(expires_at: datetime | None, now: datetime) -> int | None:
    """Whole months still to run, rounded up (at least one); None for a key without an end."""
    if expires_at is None:
        return None
    days = (expires_at - now).total_seconds() / 86400
    return max(1, math.ceil(days / 30 - 1e-9))


def add_price_rub(count: int, months: int | None) -> int:
    """Extra devices bought for a key that is already running: until its end, or for good."""
    if months is None:
        return (count * DEVICE_RUB_X2["lifetime"]) // 2
    return (count * MONTH_RUB_X2 * months) // 2


def add_price_stars(count: int, months: int | None) -> int:
    return count * DEVICE_STARS["lifetime"] if months is None else count * MONTH_STARS * months


# Not for sale: issued by the admin only. The day starts at the first activation.
TRIAL = Plan("trial", "Пробный день", 0, 1)


def get_plan(plan_id: object) -> Plan | None:
    """Any known plan, including the admin-only trial."""
    if not isinstance(plan_id, str):
        return None
    return PLANS.get(plan_id) or (TRIAL if plan_id == TRIAL.id else None)


def get_public_plan(plan_id: object) -> Plan | None:
    """Plans that can be bought on the site."""
    if not isinstance(plan_id, str):
        return None
    return PLANS.get(plan_id)


def plans_list() -> list[dict]:
    return [{**p.to_dict(), "device_rub_x2": DEVICE_RUB_X2[p.id], "device_stars": DEVICE_STARS[p.id],
             "base_devices": base_devices(), "max_devices": MAX_TOTAL_DEVICES} for p in PLANS.values()]
