"""Settings loaded from environment variables and an optional .env file.

No python-dotenv dependency: a tiny loader reads server/.env and fills
os.environ for keys that are not already set.
"""

import os
from pathlib import Path

SERVER_DIR = Path(__file__).resolve().parent.parent
ENV_FILE = SERVER_DIR / ".env"


def load_env_file(path: Path = ENV_FILE) -> None:
    """Read KEY=VALUE lines from .env into os.environ (existing vars win)."""
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        if key and key not in os.environ:
            os.environ[key] = value


def _default_db_url() -> str:
    return "sqlite:///" + (SERVER_DIR / "data" / "proxybridge.db").as_posix()


class Settings:
    """Mutable settings object (tests override attributes directly)."""

    def __init__(self) -> None:
        load_env_file()
        env = os.environ
        self.BASE_URL: str = env.get("BASE_URL", "http://127.0.0.1:8080").rstrip("/")
        self.ADMIN_TOKEN: str = env.get("ADMIN_TOKEN", "")
        # Web admin panel (/admin): login form credentials; empty = login disabled.
        self.ADMIN_LOGIN: str = env.get("ADMIN_LOGIN", "")
        self.ADMIN_PASSWORD: str = env.get("ADMIN_PASSWORD", "")
        # Comma separated emails treated as test orders in the admin stats.
        self.ADMIN_TEST_EMAILS: str = env.get("ADMIN_TEST_EMAILS", "test@proxybridge.org")
        self.YOOKASSA_SHOP_ID: str = env.get("YOOKASSA_SHOP_ID", "")
        self.YOOKASSA_SECRET_KEY: str = env.get("YOOKASSA_SECRET_KEY", "")
        self.YOOKASSA_RETURN_URL: str = env.get(
            "YOOKASSA_RETURN_URL", self.BASE_URL + "/success.html?token={token}"
        )
        self.CRYPTOPAY_API_TOKEN: str = env.get("CRYPTOPAY_API_TOKEN", "")
        # xRocket Pay (current API, JWT): invoices in USDT at their RUB rate; the webhook secret is optional.
        self.XROCKET_API_TOKEN: str = env.get("XROCKET_API_TOKEN", "")
        self.XROCKET_WEBHOOK_SECRET: str = env.get("XROCKET_WEBHOOK_SECRET", "")
        self.SMTP_HOST: str = env.get("SMTP_HOST", "")
        self.SMTP_PORT: int = int(env.get("SMTP_PORT", "587") or 587)
        self.TELEGRAM_BOT_TOKEN: str = env.get("TELEGRAM_BOT_TOKEN", "")
        self.TELEGRAM_ADMIN_IDS: str = env.get("TELEGRAM_ADMIN_IDS", "")
        self.TELEGRAM_PROXY: str = env.get("TELEGRAM_PROXY", "")
        # Telegram Stars: a separate bot sells keys; the webhook secret guards /webhook/telegram-stars.
        self.STARS_BOT_TOKEN: str = env.get("STARS_BOT_TOKEN", "")
        self.STARS_BOT_USERNAME: str = env.get("STARS_BOT_USERNAME", "")
        self.STARS_WEBHOOK_SECRET: str = env.get("STARS_WEBHOOK_SECRET", "")
        # What one Star brings after the withdrawal, in RUB (for the revenue numbers only).
        self.STARS_RUB_RATE: float = float(env.get("STARS_RUB_RATE", "1.0") or 1.0)
        self.SMTP_USER: str = env.get("SMTP_USER", "")
        self.SMTP_PASS: str = env.get("SMTP_PASS", "")
        self.SMTP_FROM: str = env.get("SMTP_FROM", "") or self.SMTP_USER
        # Reminders before a key ends and the help letter after a purchase (app/reminders.py)
        # Monthly refresh of the DB-IP Lite files used by the site tools (app/geoip.py)
        self.GEOIP_UPDATE: bool = env.get("GEOIP_UPDATE", "1").strip().lower() not in ("0", "false", "no", "")
        self.REMINDERS_ENABLED: bool = env.get("REMINDERS_ENABLED", "1").strip().lower() not in ("0", "false", "no", "")
        self.DATABASE_URL: str = env.get("DATABASE_URL", _default_db_url())
        self.MAX_DEVICES: int = int(env.get("MAX_DEVICES", "2") or 2)
        self.LOG_LEVEL: str = env.get("LOG_LEVEL", "INFO")
        # In-app proxy store. Vendor keys live only here (comma separated, one per vendor account).
        self.STORE_ENABLED: bool = (env.get("STORE_ENABLED", "1") or "1") not in ("0", "false", "no")
        # Traffic vendor accounts on the old tariff and on the new one (prices below).
        self.TRAFFIC_API_KEYS: str = env.get("TRAFFIC_API_KEYS", "")
        self.TRAFFIC_API_KEYS_NEW: str = env.get("TRAFFIC_API_KEYS_NEW", "")
        self.STORE_TRAFFIC_COST_LEGACY: str = env.get("STORE_TRAFFIC_COST_LEGACY", "mobile:6,residential:5.5,datacenter:0.9")
        self.STORE_TRAFFIC_COST_NEW: str = env.get("STORE_TRAFFIC_COST_NEW", "mobile:3,residential:3,datacenter:3")
        self.DEDICATED_API_KEYS: str = env.get("DEDICATED_API_KEYS", "")
        # Vendor API base URLs (kept out of the code).
        self.TRAFFIC_API_URL: str = env.get("TRAFFIC_API_URL", "").rstrip("/")
        self.DEDICATED_API_URL: str = env.get("DEDICATED_API_URL", "").rstrip("/")
        # Outbound HTTP proxies for the dedicated vendor API (comma separated, tried in turn)
        self.DEDICATED_HTTP_PROXY: str = env.get("DEDICATED_HTTP_PROXY", "")
        self.STORE_DC_PRICE_RUB: int = int(env.get("STORE_DC_PRICE_RUB", "400") or 400)
        self.STORE_DC_DAYS: int = int(env.get("STORE_DC_DAYS", "30") or 30)
        self.STORE_DC_MONTHS: str = env.get("STORE_DC_MONTHS", "1,2,3,6")
        self.STORE_DC_STEP_RUB: int = int(env.get("STORE_DC_STEP_RUB", "25") or 0)
        self.STORE_DC_MIN_MONTH_RUB: int = int(env.get("STORE_DC_MIN_MONTH_RUB", "300") or 0)
        # Static residential (ISP) dedicated IP: price per month and the terms on sale (months)
        self.STORE_ISP_PRICE_RUB: int = int(env.get("STORE_ISP_PRICE_RUB", "850") or 850)
        self.STORE_ISP_MONTHS: str = env.get("STORE_ISP_MONTHS", "1,2,3,6")
        # every next term on sale is this much cheaper per month, never below the floor
        self.STORE_ISP_STEP_RUB: int = int(env.get("STORE_ISP_STEP_RUB", "50") or 0)
        self.STORE_ISP_MIN_MONTH_RUB: int = int(env.get("STORE_ISP_MIN_MONTH_RUB", "500") or 0)
        # Selling price basis per GB, USD (plus the payment fee and markup). An account is used for a
        # type only when its cost for that type is not above this, so traffic is never sold at a loss.
        self.STORE_TRAFFIC_USD_PER_GB: str = env.get("STORE_TRAFFIC_USD_PER_GB", "mobile:3,residential:3,datacenter:0.9")
        # Highest per-GB cost an account may have to be used for a type, USD. Empty = the selling
        # basis above (never sell at a loss). Set higher on purpose to sell a type below cost.
        self.STORE_TRAFFIC_MAX_COST: str = env.get("STORE_TRAFFIC_MAX_COST", "")
        self.STORE_FEE_PCT: float = float(env.get("STORE_FEE_PCT", "4.5") or 4.5)
        self.STORE_MARKUP_PCT: float = float(env.get("STORE_MARKUP_PCT", "0") or 0)
        self.STORE_MIN_GB: int = int(env.get("STORE_MIN_GB", "1") or 1)
        self.STORE_MAX_GB: int = int(env.get("STORE_MAX_GB", "100") or 100)
        # Used only when the central bank rate cannot be fetched.
        self.STORE_USD_RUB_FALLBACK: float = float(env.get("STORE_USD_RUB_FALLBACK", "0") or 0)
        # Telegram warning when a vendor account balance drops below this, USD.
        self.STORE_LOW_BALANCE_USD: float = float(env.get("STORE_LOW_BALANCE_USD", "10") or 10)
        self.CHECKOUT_RATE_LIMIT: int = int(env.get("CHECKOUT_RATE_LIMIT", "5") or 5)  # checkouts per IP per 15 minutes

    @staticmethod
    def _split(value: str) -> list[str]:
        return [v.strip() for v in (value or "").replace(";", ",").split(",") if v.strip()]

    @property
    def traffic_keys(self) -> list[str]:
        return self._split(self.TRAFFIC_API_KEYS)

    @property
    def traffic_keys_new(self) -> list[str]:
        return self._split(self.TRAFFIC_API_KEYS_NEW)

    @staticmethod
    def parse_prices(value: str) -> dict[str, float]:
        out = {}
        for part in (value or "").split(","):
            if ":" in part:
                name, num = part.split(":", 1)
                try:
                    out[name.strip()] = float(num)
                except ValueError:
                    pass
        return out

    def traffic_costs(self, tariff: str) -> dict[str, float]:
        return self.parse_prices(self.STORE_TRAFFIC_COST_NEW if tariff == "new" else self.STORE_TRAFFIC_COST_LEGACY)

    @property
    def dedicated_keys(self) -> list[str]:
        return self._split(self.DEDICATED_API_KEYS)

    def return_url(self, token: str) -> str:
        return self.YOOKASSA_RETURN_URL.replace("{token}", token)

    @property
    def test_emails(self) -> set[str]:
        return {e.strip().lower() for e in (self.ADMIN_TEST_EMAILS or "").split(",") if e.strip()}

    @property
    def smtp_configured(self) -> bool:
        return bool(self.SMTP_HOST)


settings = Settings()
