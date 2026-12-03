"""IP location from the free DB-IP Lite databases (CC BY 4.0, https://db-ip.com), read locally.

The site tools look up visitor and proxy addresses here, so no third party sees them.
The files live in data/geo/ and are refreshed once a month in the background (DB-IP publishes
a new month at its start). Without the files every lookup returns {} and the caller falls back.
"""

import gzip
import logging
import shutil
import threading
from datetime import datetime, timedelta
from pathlib import Path

import httpx

from .config import SERVER_DIR

logger = logging.getLogger(__name__)

GEO_DIR = SERVER_DIR / "data" / "geo"
FILES = {"city": "dbip-city-lite.mmdb", "asn": "dbip-asn-lite.mmdb"}
URL = "https://download.db-ip.com/free/dbip-{kind}-lite-{month}.mmdb.gz"
MAX_AGE = timedelta(days=32)

_lock = threading.Lock()
_readers: dict[str, object] = {}
_mtimes: dict[str, float] = {}


def _reader(kind: str):
    """An open maxminddb reader, reopened when the file changes. None when missing."""
    path = GEO_DIR / FILES[kind]
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return None
    with _lock:
        if _readers.get(kind) is None or _mtimes.get(kind) != mtime:
            try:
                import maxminddb
                old = _readers.get(kind)
                _readers[kind] = maxminddb.open_database(str(path))
                _mtimes[kind] = mtime
                if old is not None:
                    try:
                        old.close()
                    except Exception:  # noqa: BLE001
                        pass
            except Exception as exc:  # noqa: BLE001
                logger.warning("geoip: cannot open %s: %s", path, exc)
                _readers[kind] = None
        return _readers.get(kind)


def _name(names: dict | None, lang: str) -> str:
    names = names or {}
    return names.get(lang) or names.get("en") or ""


def lookup(ip: str, lang: str = "ru") -> dict:
    """{"country_code", "country", "region", "city", "asn", "org"} with what is known, or {}."""
    out: dict = {}
    city = _reader("city")
    if city is not None:
        try:
            r = city.get(ip) or {}
        except ValueError:
            r = {}
        country = r.get("country") or {}
        if country.get("iso_code"):
            out["country_code"] = country["iso_code"]
            out["country"] = _name(country.get("names"), lang)
        subs = r.get("subdivisions") or []
        if subs:
            out["region"] = _name(subs[0].get("names"), lang)
        if r.get("city"):
            out["city"] = _name(r["city"].get("names"), lang)
    asn = _reader("asn")
    if asn is not None:
        try:
            a = asn.get(ip) or {}
        except ValueError:
            a = {}
        if a.get("autonomous_system_number"):
            out["asn"] = int(a["autonomous_system_number"])
            out["org"] = a.get("autonomous_system_organization") or ""
    return out


def available() -> bool:
    return _reader("city") is not None


def _download(kind: str) -> bool:
    now = datetime.utcnow()
    months = [now.strftime("%Y-%m"), (now.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")]
    GEO_DIR.mkdir(parents=True, exist_ok=True)
    target = GEO_DIR / FILES[kind]
    for month in months:
        url = URL.format(kind=kind, month=month)
        tmp_gz = target.with_suffix(".mmdb.gz.part")
        tmp = target.with_suffix(".mmdb.part")
        try:
            with httpx.stream("GET", url, timeout=120, follow_redirects=True) as r:
                if r.status_code != 200:
                    continue
                with open(tmp_gz, "wb") as f:
                    for chunk in r.iter_bytes(1 << 16):
                        f.write(chunk)
            with gzip.open(tmp_gz, "rb") as src, open(tmp, "wb") as dst:
                shutil.copyfileobj(src, dst)
            import maxminddb
            maxminddb.open_database(str(tmp)).close()  # refuse a broken file
            tmp.replace(target)
            logger.info("geoip: %s updated from %s", kind, month)
            return True
        except Exception as exc:  # noqa: BLE001
            logger.warning("geoip: download %s failed: %s", url, exc)
        finally:
            for t in (tmp_gz, tmp):
                try:
                    t.unlink()
                except OSError:
                    pass
    return False


def refresh_if_old() -> None:
    for kind, name in FILES.items():
        path = GEO_DIR / name
        try:
            fresh = datetime.utcnow() - datetime.utcfromtimestamp(path.stat().st_mtime) < MAX_AGE
        except OSError:
            fresh = False
        if not fresh:
            _download(kind)


def updater(stop: threading.Event) -> None:
    """Checks once a day whether the databases are older than a month."""
    if stop.wait(60):
        return
    while True:
        try:
            refresh_if_old()
        except Exception as exc:  # noqa: BLE001
            logger.warning("geoip: refresh failed: %s", exc)
        if stop.wait(24 * 3600):
            return
