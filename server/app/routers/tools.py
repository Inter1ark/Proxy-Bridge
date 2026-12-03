"""Public endpoints of the site tools: /proksi-cheker/ and /proverka-ip/."""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from .. import geoip, tools
from ..admin_auth import client_ip
from ..db import get_db
from ..errors import ApiError

router = APIRouter(prefix="/api/tools", tags=["tools"])

NO_STORE = {"Cache-Control": "no-store"}
# Headers a proxy on the way may add to a plain HTTP request.
PROXY_HEADERS = ("via", "forwarded", "proxy-connection", "x-proxy-id", "client-ip", "true-client-ip",
                 "x-originating-ip", "x-client-ip")


class ProxyCheckRequest(BaseModel):
    proxies: str = ""
    type: str = "auto"
    lang: str = "ru"


@router.post("/proxy-check")
def proxy_check(req: ProxyCheckRequest, request: Request, db: Session = Depends(get_db)):
    lines = list(dict.fromkeys(x.strip() for x in (req.proxies or "").splitlines() if x.strip()))
    if not lines:
        raise ApiError(400, "empty")
    if len(lines) > tools.MAX_LINES:
        raise ApiError(400, "too_many")
    forced = req.type if req.type in ("auto", "http", "socks5") else "auto"
    lang = "en" if req.lang == "en" else "ru"
    ip = client_ip(request)
    if not tools.allow(f"proxy:{ip}", len(lines), tools.MAX_PROXIES_PER_WINDOW):
        raise ApiError(429, "rate_limited")
    results = tools.check_many(lines, forced, lang)
    visitor = tools.visitor_id(ip)
    for line, r in zip(lines, results):
        clean = r.get("clean") or {}
        tools.log_event(db, "proxy", visitor, ok=bool(r.get("ok")), code=r.get("error"), ptype=r.get("type"),
                        country=(r.get("country_code") or "")[:2] or None, ms=r.get("ms"), udp=r.get("udp"),
                        extra=_event_extra(r, forced), ip=ip[:45], target=tools.target_of(line), line=line[:300],
                        exit_ip=(r.get("ip") or None), score=clean.get("score"), kind=r.get("kind") or None)
    return JSONResponse({"ok": True, "results": results, "max_lines": tools.MAX_LINES}, headers=NO_STORE)


def _event_extra(r: dict, forced: str) -> dict | None:
    extra = {}
    if forced != "auto":
        extra["forced"] = forced
    c = r.get("clean") or {}
    if c:
        extra["clean"] = c.get("verdict")
        extra["listed"] = c.get("listed")
    if r.get("kind"):
        extra["kind"] = r["kind"]
    return extra or None


def _upstream_forwarded_for(request: Request) -> str:
    """X-Forwarded-For as the visitor sent it: nginx appends the address it saw at the end."""
    xff = [x.strip() for x in (request.headers.get("x-forwarded-for") or "").split(",") if x.strip()]
    return ", ".join(xff[:-1]) if request.headers.get("x-real-ip") else ", ".join(xff)


@router.get("/ip")
def my_ip(request: Request, lang: str = "ru", db: Session = Depends(get_db)):
    ip = client_ip(request)
    lang = "en" if lang == "en" else "ru"
    info = {"ip": ip, "family": 6 if ":" in ip else 4, **geoip.lookup(ip, lang)}
    headers = {h: request.headers.get(h) for h in PROXY_HEADERS if request.headers.get(h)}
    upstream = _upstream_forwarded_for(request)
    if upstream:
        headers["x-forwarded-for"] = upstream
    info["proxy_headers"] = {k: v[:200] for k, v in headers.items()}
    info["user_agent"] = (request.headers.get("user-agent") or "")[:300]
    info["accept_language"] = (request.headers.get("accept-language") or "")[:120]
    info["geo_source"] = "DB-IP" if geoip.available() else ""
    tools.log_event(db, "ip", tools.visitor_id(ip), ok=True, country=info.get("country_code"),
                    extra={"headers": sorted(headers)} if headers else None, ip=ip[:45],
                    target=(info.get("org") or "")[:200] or None)
    return JSONResponse(info, headers=NO_STORE)


class IpReport(BaseModel):
    webrtc: str = ""     # same | other | none
    tz: str = ""         # match | mismatch | unknown
    ipv6: str = ""       # none | same | other
    lang: str = ""       # match | mismatch | unknown


ALLOWED = {"webrtc": ("same", "other", "none"), "tz": ("match", "mismatch", "unknown"),
           "ipv6": ("none", "same", "other"), "lang": ("match", "mismatch", "unknown")}


@router.post("/ip/report")
def ip_report(req: IpReport, request: Request, db: Session = Depends(get_db)):
    """What the page found in the browser (WebRTC, time zone, IPv6): only the verdicts."""
    ip = client_ip(request)
    if not tools.allow(f"ipr:{ip}", 1, tools.MAX_IP_REPORTS_PER_WINDOW):
        raise ApiError(429, "rate_limited")
    data = {k: v for k, v in req.model_dump().items() if v in ALLOWED[k]}
    tools.log_event(db, "ip_report", tools.visitor_id(ip), ok=data.get("webrtc") != "other" and data.get("ipv6") != "other",
                    extra=data, ip=ip[:45])
    return JSONResponse({"ok": True}, headers=NO_STORE)
