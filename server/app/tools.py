"""Site tools: the online proxy checker and the "my IP" check.

The proxy check repeats what the desktop app does (gui/Services/ProxyChecker.cs and
Socks5UdpProbe.cs): a request to ip-api.com through the proxy (ipinfo.io as a fallback) gives the
exit IP and its location, and for SOCKS5 a STUN request through UDP ASSOCIATE tells whether the
proxy relays UDP.

The server connects to addresses typed by strangers, so every proxy host is resolved first and
must be a public unicast address; the connection then goes to that resolved IP literal, which
rules out DNS rebinding. Checks are rate limited per visitor and run with a global limit.
Nothing about the proxy itself (host, login, password) is stored: tool_events keeps only the
outcome for the admin statistics.
"""

import hashlib
import ipaddress
import json
import logging
import os
import socket
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import dataclass
from datetime import date
from urllib.parse import quote, unquote

import httpx

from . import geoip
from .config import settings
from .models import ToolEvent

logger = logging.getLogger(__name__)

MAX_LINES = 10                 # proxies in one request
WINDOW_SEC = 600               # rate limit window
MAX_PROXIES_PER_WINDOW = 40    # proxies one visitor may check in the window
MAX_IP_REPORTS_PER_WINDOW = 20
CONNECT_TIMEOUT = 6.0
REQUEST_TIMEOUT = 12.0
PRIMARY_TIMEOUT = 5.0          # ip-api.com read timeout: it drops banned exits without an answer
PRIMARY_GRACE = 2.5            # extra wait for ip-api after the fallback has already answered
UDP_TIMEOUT = 3.0

PRIMARY_URL = ("http://ip-api.com/json/?fields=status,message,country,countryCode,city,isp,org,as,mobile,proxy,hosting,query"
               "&lang={lang}")
FALLBACK_URL = "https://ipinfo.io/json"
ECHO_URL = "https://api.ipify.org?format=json"
STUN_SERVERS = (("stun.cloudflare.com", 3478), ("stun.l.google.com", 19302))

ERR_FORMAT = "bad_format"
ERR_BLOCKED = "blocked_address"
ERR_DNS = "dns_failed"
ERR_AUTH = "auth_failed"
ERR_UNREACHABLE = "unreachable"
ERR_TIMEOUT = "timeout"
ERR_BAD_RESPONSE = "bad_response"
ERR_NOT_PROXY = "not_proxy"

_pool = ThreadPoolExecutor(max_workers=8, thread_name_prefix="proxy-check")
_probe_pool = ThreadPoolExecutor(max_workers=16, thread_name_prefix="proxy-probe")
_dns_pool = ThreadPoolExecutor(max_workers=16, thread_name_prefix="dnsbl")

# Public blacklists queried by DNS for the exit IP (zone, weight in the score).
# Spamhaus ZEN answers 127.0.0.10/11 for the policy list of dynamic consumer ranges: that is not
# a sign of abuse, so it is shown but not counted.
DNSBL = (
    ("Spamhaus", "zen.spamhaus.org", 35),
    ("DroneBL", "dnsbl.dronebl.org", 35),
    ("SpamCop", "bl.spamcop.net", 15),
    ("Barracuda", "b.barracudacentral.org", 15),
    ("PSBL", "psbl.surriel.com", 10),
    ("UCEPROTECT", "dnsbl-1.uceprotect.net", 10),
    ("Mailspike", "bl.mailspike.net", 10),
    ("s5h", "all.s5h.net", 10),
)
DNSBL_TIMEOUT = 3.0
_hits: dict[str, deque] = {}
_hits_lock = threading.Lock()


# ---------------------------------------------------------------------------
# Parsing (same rules as gui/Services/ProxyTools.cs ProxyParser.TryParse)
# ---------------------------------------------------------------------------

@dataclass
class Proxy:
    type: str          # "socks5" | "http"
    host: str
    port: int
    user: str = ""
    password: str = ""
    explicit: bool = False   # the type came from a scheme in the line

    @property
    def has_auth(self) -> bool:
        return bool(self.user or self.password)


def _split_host_port(s: str) -> tuple[str, int] | None:
    s = s.strip()
    if s.startswith("["):
        close = s.find("]")
        if close < 0 or close + 1 >= len(s) or s[close + 1] != ":":
            return None
        host, port = s[1:close], s[close + 2:]
    else:
        if s.count(":") != 1:
            return None
        host, port = s.split(":")
    if not host or not port.isdigit() or not 0 < int(port) < 65536:
        return None
    return host, int(port)


def parse_proxy(line: str) -> Proxy | None:
    s = (line or "").strip()
    if not s or " " in s or "\t" in s:
        return None
    ptype, explicit = "socks5", False
    if "://" in s:
        scheme, s = s.split("://", 1)
        scheme = scheme.lower()
        if scheme in ("http", "https"):
            ptype = "http"
        elif scheme in ("socks5", "socks5h", "socks"):
            ptype = "socks5"
        else:
            return None
        explicit = True
        s = s.rstrip("/")
    if "@" in s:
        left, right = s.rsplit("@", 1)
        hp = _split_host_port(right)
        if hp is None and _split_host_port(left) is not None:
            left, right = right, left
            hp = _split_host_port(right)
        if hp is None:
            return None
        user, _, password = left.partition(":")
        return Proxy(ptype, hp[0], hp[1], unquote(user), unquote(password), explicit)
    if s.startswith("["):
        hp = _split_host_port(s)
        return Proxy(ptype, hp[0], hp[1], explicit=explicit) if hp else None
    parts = s.split(":")
    if len(parts) < 2 or not parts[0].strip() or not parts[1].strip().isdigit():
        return None
    port = int(parts[1])
    if not 0 < port < 65536:
        return None
    user = password = ""
    if len(parts) == 3:
        password = parts[2].strip()
    elif len(parts) >= 4:
        user, password = parts[2].strip(), ":".join(parts[3:]).strip()
    return Proxy(ptype, parts[0].strip(), port, user, password, explicit)


def target_of(line: str) -> str | None:
    """The proxy without its password, for the admin list (the full line is kept separately)."""
    p = parse_proxy(line)
    if p is None:
        return (line or "").strip()[:60] or None
    host = f"[{p.host}]" if ":" in p.host else p.host
    scheme = (p.type + "://") if p.explicit else ""
    return f"{scheme}{p.user + '@' if p.user else ''}{host}:{p.port}"[:200]


def mask(p: Proxy) -> str:
    """host:port with the login shortened and no password, for the results table."""
    host = f"[{p.host}]" if ":" in p.host else p.host
    if not p.has_auth:
        return f"{host}:{p.port}"
    u = p.user[:2] + "…" if len(p.user) > 2 else p.user
    return f"{u}:••••@{host}:{p.port}"


# ---------------------------------------------------------------------------
# Address guard
# ---------------------------------------------------------------------------

def _own_addresses() -> set[str]:
    raw = os.environ.get("TOOLS_BLOCK_IPS", "")
    return {x.strip() for x in raw.split(",") if x.strip()}


def is_public(ip: str) -> bool:
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    if isinstance(a, ipaddress.IPv6Address) and a.ipv4_mapped:
        a = a.ipv4_mapped
    return a.is_global and not a.is_multicast and str(a) not in _own_addresses()


def resolve(host: str, port: int) -> str:
    """The first IPv4 (else IPv6) address of a proxy host. Raises ValueError(code)."""
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError, OSError):
        raise ValueError(ERR_DNS)
    addrs = list(dict.fromkeys(i[4][0] for i in infos))
    if not addrs:
        raise ValueError(ERR_DNS)
    if not all(is_public(a) for a in addrs):
        raise ValueError(ERR_BLOCKED)
    v4 = [a for a in addrs if ":" not in a]
    return (v4 or addrs)[0]


# ---------------------------------------------------------------------------
# Checks
# ---------------------------------------------------------------------------

def _recv_exact(sock: socket.socket, n: int) -> bytes | None:
    buf = b""
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            return None
        buf += chunk
    return buf


def _socks_hello(ip: str, port: int, p: Proxy) -> tuple[socket.socket, bytes] | None:
    """Open TCP, send the SOCKS5 greeting. Returns (socket, 2-byte answer) or None if not SOCKS5."""
    s = socket.create_connection((ip, port), timeout=CONNECT_TIMEOUT)
    s.settimeout(CONNECT_TIMEOUT)
    s.sendall(bytes([5, 2, 0, 2]) if p.has_auth else bytes([5, 1, 0]))
    try:
        hello = _recv_exact(s, 2)
    except (socket.timeout, OSError):
        hello = None
    if not hello or hello[0] != 5:
        s.close()
        return None
    return s, hello


def detect_type(ip: str, port: int, p: Proxy) -> str:
    """socks5 when the server answers the SOCKS5 greeting, otherwise http."""
    try:
        r = _socks_hello(ip, port, p)
    except socket.timeout:
        raise ValueError(ERR_TIMEOUT)
    except OSError:
        raise ValueError(ERR_UNREACHABLE)
    if r is None:
        return "http"
    r[0].close()
    return "socks5"


def proxy_latency(ip: str, port: int, tries: int = 3) -> int | None:
    """Delay of the proxy itself in ms: the fastest of a few TCP connects from this server. The request
    through the proxy also pays for the target site and its TLS, which says little about the proxy."""
    best = None
    for _ in range(tries):
        started = time.monotonic()
        try:
            socket.create_connection((ip, port), timeout=CONNECT_TIMEOUT).close()
        except OSError:
            continue
        ms = (time.monotonic() - started) * 1000
        best = ms if best is None else min(best, ms)
    return None if best is None else max(1, round(best))


def _proxy_url(t: str, ip: str, port: int, p: Proxy) -> str:
    host = f"[{ip}]" if ":" in ip else ip
    auth = f"{quote(p.user, safe='')}:{quote(p.password, safe='')}@" if p.has_auth else ""
    return f"{'http' if t == 'http' else 'socks5'}://{auth}{host}:{port}"


def _classify(exc: Exception) -> str:
    text = str(exc).lower()
    if "407" in text or "auth" in text or "credential" in text or "password" in text:
        return ERR_AUTH
    if isinstance(exc, (httpx.ConnectTimeout, httpx.ReadTimeout, httpx.PoolTimeout, httpx.WriteTimeout)):
        return ERR_TIMEOUT
    if isinstance(exc, httpx.ProxyError):
        return ERR_NOT_PROXY if "socks" in text or "invalid" in text or "protocol" in text else ERR_UNREACHABLE
    if isinstance(exc, (httpx.ConnectError, httpx.RemoteProtocolError, OSError)):
        return ERR_UNREACHABLE
    return ERR_BAD_RESPONSE


def _client(url: str, read: float) -> httpx.Client:
    return httpx.Client(proxy=url, timeout=httpx.Timeout(read, connect=CONNECT_TIMEOUT), follow_redirects=False, trust_env=False)


def _probe_primary(url: str, t: str, lang: str) -> dict:
    """ip-api.com: exit address with the proxy/hosting/mobile flags. It silently drops requests from
    exits it has banned, so it gets a short read timeout and never decides alone that a proxy is dead."""
    started = time.monotonic()
    try:
        with _client(url, PRIMARY_TIMEOUT) as c:
            r = c.get(PRIMARY_URL.format(lang="ru" if lang == "ru" else "en"))
            ms = int((time.monotonic() - started) * 1000)
            if r.status_code == 407:
                return {"ok": False, "error": ERR_AUTH}
            try:
                j = r.json()
            except ValueError:
                j = {}
            if j.get("status") == "success" and j.get("query"):
                asn = (j.get("as") or "").split(" ", 1)[0]
                return {"ok": True, "ms": ms, "ip": j["query"], "country_code": (j.get("countryCode") or "").upper(),
                        "country": j.get("country") or "", "city": j.get("city") or "",
                        "isp": j.get("isp") or j.get("org") or "", "asn": asn if asn.startswith("AS") else "",
                        "flags": {"proxy": j.get("proxy"), "hosting": j.get("hosting"), "mobile": j.get("mobile")}}
            # A web server on this port answers the proxy request with its own page: not a proxy.
            return {"ok": False, "error": ERR_BAD_RESPONSE, "not_proxy_hint": not j and t == "http"}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": _classify(exc)}


def _probe_fallback(url: str, lang: str) -> dict:
    """ipinfo.io, then a bare address echo with the country from our own database."""
    last: dict = {"ok": False, "error": ERR_BAD_RESPONSE}
    for target in (FALLBACK_URL, ECHO_URL):
        started = time.monotonic()
        try:
            with _client(url, REQUEST_TIMEOUT if target == FALLBACK_URL else PRIMARY_TIMEOUT) as c:
                r = c.get(target)
                ms = int((time.monotonic() - started) * 1000)
                if r.status_code == 407:
                    return {"ok": False, "error": ERR_AUTH}
                j = r.json()
        except httpx.ProxyError as exc:
            return {"ok": False, "error": _classify(exc), "proxy_error": True}
        except Exception as exc:  # noqa: BLE001
            last = {"ok": False, "error": _classify(exc)}
            continue
        if isinstance(j, dict) and j.get("ip"):
            cc = (j.get("country") or "").upper()
            g = geoip.lookup(j["ip"], lang)
            org = j.get("org") or ""
            return {"ok": True, "ms": ms, "ip": j["ip"], "country_code": cc or g.get("country_code", ""),
                    "country": g.get("country", cc), "city": j.get("city") or g.get("city", ""),
                    "isp": org.split(" ", 1)[1] if org.startswith("AS") and " " in org else org or g.get("org", ""),
                    "asn": org.split(" ", 1)[0] if org.startswith("AS") else (f"AS{g['asn']}" if g.get("asn") else ""),
                    "flags": {}}
    return last


def _http_probe(t: str, ip: str, port: int, p: Proxy, lang: str) -> dict:
    """Ask two independent services through the proxy at the same time. The proxy is alive when either
    answers, and the delay shown is the faster answer, so one unreachable service cannot turn a good
    proxy into a dead one or add its timeout to the delay."""
    url = _proxy_url(t, ip, port, p)
    fp = _probe_pool.submit(_probe_primary, url, t, lang)
    ff = _probe_pool.submit(_probe_fallback, url, lang)
    fb = ff.result()
    try:
        # ip-api carries the flags, so give it a little longer than the fallback took, not its whole timeout.
        pr = fp.result(timeout=PRIMARY_GRACE if fb.get("ok") else None)
    except FutureTimeout:
        pr = {"ok": False, "error": ERR_TIMEOUT}
    if pr.get("ok"):
        if fb.get("ok"):
            pr["ms"] = min(pr["ms"], fb["ms"])
        return pr
    if fb.get("ok"):
        return fb
    if ERR_AUTH in (pr.get("error"), fb.get("error")):
        return {"ok": False, "error": ERR_AUTH}
    if pr.get("not_proxy_hint") and fb.get("proxy_error"):
        return {"ok": False, "error": ERR_NOT_PROXY}
    err = fb.get("error") if pr.get("error") in (ERR_TIMEOUT, ERR_BAD_RESPONSE) else pr.get("error")
    return {"ok": False, "error": err or ERR_BAD_RESPONSE}


def _stun_request() -> tuple[bytes, bytes]:
    tid = os.urandom(12)
    return bytes([0, 1, 0, 0, 0x21, 0x12, 0xA4, 0x42]) + tid, tid


def _parse_stun(data: bytes, tid: bytes) -> str | None:
    """Mapped address from a SOCKS5-wrapped STUN Binding Response."""
    if len(data) < 10 + 20 or data[2] != 0:
        return None
    atyp = data[3]
    off = {1: 10, 4: 22}.get(atyp, 5 + data[4] + 2 if atyp == 3 else -1)
    if off < 0 or len(data) < off + 20:
        return None
    body = data[off:]
    if body[0:2] != b"\x01\x01" or body[8:20] != tid:
        return None
    mlen = int.from_bytes(body[2:4], "big")
    i = 20
    while i + 4 <= min(len(body), 20 + mlen):
        at, alen = int.from_bytes(body[i:i + 2], "big"), int.from_bytes(body[i + 2:i + 4], "big")
        v = body[i + 4:i + 4 + alen]
        if at in (0x0020, 0x0001) and len(v) >= 8 and v[1] == 1:
            raw = v[4:8]
            if at == 0x0020:
                raw = bytes(b ^ m for b, m in zip(raw, b"\x21\x12\xA4\x42"))
            return socket.inet_ntoa(raw)
        i += 4 + alen + ((4 - alen % 4) % 4)
    return None


def udp_probe(ip: str, port: int, p: Proxy) -> dict:
    """{"udp": True|False|None, "udp_ip": str}. None means the check itself could not finish."""
    try:
        r = _socks_hello(ip, port, p)
        if r is None:
            return {"udp": False}
        s, hello = r
        with s:
            if hello[1] == 2:
                u, w = p.user.encode(), p.password.encode()
                s.sendall(bytes([1, len(u)]) + u + bytes([len(w)]) + w)
                ar = _recv_exact(s, 2)
                if not ar or ar[1] != 0:
                    return {"udp": None}
            elif hello[1] != 0:
                return {"udp": None}
            s.sendall(bytes([5, 3, 0, 1, 0, 0, 0, 0, 0, 0]))
            rep = _recv_exact(s, 4)
            if not rep or rep[1] != 0:
                return {"udp": False}
            if rep[3] == 1:
                a = _recv_exact(s, 6)
                relay_ip, relay_port = socket.inet_ntoa(a[:4]), int.from_bytes(a[4:6], "big")
            elif rep[3] == 4:
                a = _recv_exact(s, 18)
                relay_ip, relay_port = socket.inet_ntop(socket.AF_INET6, a[:16]), int.from_bytes(a[16:18], "big")
            elif rep[3] == 3:
                ln = _recv_exact(s, 1)
                a = _recv_exact(s, ln[0] + 2)
                relay_port = int.from_bytes(a[-2:], "big")
                try:
                    relay_ip = resolve(a[:-2].decode("ascii", "replace"), relay_port)
                except ValueError:
                    relay_ip = ip
            else:
                return {"udp": None}
            # 0.0.0.0 (allowed by RFC 1928) or a private relay address: use the proxy address itself
            if not is_public(relay_ip):
                relay_ip = ip
            fam = socket.AF_INET6 if ":" in relay_ip else socket.AF_INET
            with socket.socket(fam, socket.SOCK_DGRAM) as u:
                u.settimeout(UDP_TIMEOUT)
                for host, sport in STUN_SERVERS:
                    try:
                        sip = socket.gethostbyname(host)
                    except OSError:
                        continue
                    req, tid = _stun_request()
                    pkt = bytes([0, 0, 0, 1]) + socket.inet_aton(sip) + sport.to_bytes(2, "big") + req
                    for _ in range(2):
                        u.sendto(pkt, (relay_ip, relay_port))
                        try:
                            data, _ = u.recvfrom(2048)
                        except (socket.timeout, OSError):
                            continue
                        mapped = _parse_stun(data, tid)
                        if mapped:
                            return {"udp": True, "udp_ip": mapped}
            return {"udp": False}
    except (socket.timeout, OSError):
        return {"udp": None}
    except Exception as exc:  # noqa: BLE001
        logger.info("udp probe failed: %s", exc)
        return {"udp": None}


# Blacklists refuse queries that come through big public resolvers (Spamhaus answers 127.255.255.254
# via 8.8.8.8 or 1.1.1.1), so the lookups go straight to Quad9, which they serve.
DNSBL_RESOLVERS = ("9.9.9.9", "149.112.112.112")


def _dns_a(name: str, server: str, timeout: float) -> list[str] | None:
    """A records of name from one resolver: list (empty for NXDOMAIN), None when it did not answer."""
    qid = os.urandom(2)
    q = qid + b"\x01\x00\x00\x01\x00\x00\x00\x00\x00\x00"
    for label in name.rstrip(".").split("."):
        b = label.encode("ascii", "ignore")[:63]
        q += bytes([len(b)]) + b
    q += b"\x00\x00\x01\x00\x01"
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(timeout)
        try:
            s.sendto(q, (server, 53))
            data, _ = s.recvfrom(1500)
        except OSError:
            return None
    if len(data) < 12 or data[:2] != qid:
        return None
    rcode = data[3] & 0x0F
    if rcode == 3:
        return []
    if rcode != 0:
        return None
    an = int.from_bytes(data[6:8], "big")
    i = 12
    while i < len(data) and data[i] != 0:      # skip the question name
        i += 1 + data[i]
    i += 5
    out = []
    for _ in range(an):
        if i >= len(data):
            break
        if data[i] & 0xC0 == 0xC0:
            i += 2
        else:
            while i < len(data) and data[i] != 0:
                i += 1 + data[i]
            i += 1
        if i + 10 > len(data):
            break
        rtype, rdlen = int.from_bytes(data[i:i + 2], "big"), int.from_bytes(data[i + 8:i + 10], "big")
        i += 10
        if rtype == 1 and rdlen == 4:
            out.append(socket.inet_ntoa(data[i:i + 4]))
        i += rdlen
    return out


def _dnsbl_one(rev: str, zone: str) -> str:
    # Quad9 nodes differ: some forward the query in a way the list refuses (127.255.255.x),
    # so a refusal or a lost answer is retried through the other address.
    for server in DNSBL_RESOLVERS + DNSBL_RESOLVERS[:1]:
        addrs = _dns_a(f"{rev}.{zone}", server, 1.2)
        if addrs is None:
            continue
        if not addrs:
            return "clean"
        codes = [a for a in addrs if a.startswith("127.") and not a.startswith("127.255.255.")]
        if not codes:
            continue
        if zone == "zen.spamhaus.org" and all(a in ("127.0.0.10", "127.0.0.11") for a in codes):
            return "policy"
        return "listed"
    return "error"


def blacklists(ip: str) -> list[dict]:
    """[{"name", "state": clean|listed|policy|error}] for an IPv4 address; [] for IPv6."""
    if ":" in ip:
        return []
    try:
        socket.inet_aton(ip)
    except OSError:
        return []
    rev = ".".join(reversed(ip.split(".")))
    futures = [(name, _dns_pool.submit(_dnsbl_one, rev, zone)) for name, zone, _ in DNSBL]
    deadline = time.monotonic() + DNSBL_TIMEOUT
    out = []
    for name, f in futures:
        try:
            state = f.result(timeout=max(0.05, deadline - time.monotonic()))
        except Exception:  # noqa: BLE001
            state = "error"
        out.append({"name": name, "state": state})
    return out


def cleanliness(ip: str, flags: dict) -> dict:
    """Score 0..100 from public blacklists and the proxy/VPN flag of ip-api.com."""
    lists = blacklists(ip)
    weight = {name: w for name, _, w in DNSBL}
    score = 100
    for item in lists:
        if item["state"] == "listed":
            score -= weight.get(item["name"], 10)
    if flags.get("proxy"):
        score -= 25
    score = max(0, score)
    listed = sum(1 for x in lists if x["state"] == "listed")
    checked = sum(1 for x in lists if x["state"] != "error")
    verdict = "clean" if not listed and not flags.get("proxy") else "warn" if score >= 50 else "bad"
    return {"score": score, "verdict": verdict, "listed": listed, "checked": checked, "lists": lists,
            "proxy": flags.get("proxy"), "hosting": flags.get("hosting"), "mobile": flags.get("mobile"),
            "policy": any(x["state"] == "policy" for x in lists)}


def check_one(line: str, forced: str = "auto", lang: str = "ru") -> dict:
    p = parse_proxy(line)
    if p is None:
        return {"input": (line or "")[:60], "ok": False, "error": ERR_FORMAT}
    out = {"input": mask(p)}
    if forced in ("http", "socks5") and not p.explicit:
        p.type, p.explicit = forced, True
    try:
        ip = resolve(p.host, p.port)
        t = p.type if p.explicit else detect_type(ip, p.port, p)
    except ValueError as e:
        return {**out, "ok": False, "error": str(e), "type": p.type}
    lat = _probe_pool.submit(proxy_latency, ip, p.port)
    res = _http_probe(t, ip, p.port, p, lang)
    if res.get("ok"):
        try:
            own = lat.result(timeout=CONNECT_TIMEOUT * 3 + 1)
        except Exception:  # noqa: BLE001
            own = None
        res["ms_request"] = res.get("ms")
        if own is not None:
            res["ms"] = own
    flags = res.pop("flags", None) or {}
    out.update(res, type=t)
    if not res.get("ok"):
        return out
    clean = _dns_pool.submit(cleanliness, res["ip"], flags) if res.get("ip") else None
    if t == "socks5":
        out.update(udp_probe(ip, p.port, p))
    else:
        out["udp"] = False
    if clean is not None:
        try:
            out["clean"] = clean.result(timeout=DNSBL_TIMEOUT + 2)
        except Exception:  # noqa: BLE001
            out["clean"] = None
    out["kind"] = "mobile" if flags.get("mobile") else "hosting" if flags.get("hosting") else (
        "residential" if flags.get("hosting") is False else "")
    return out


def check_many(lines: list[str], forced: str, lang: str) -> list[dict]:
    futures = [_pool.submit(check_one, line, forced, lang) for line in lines]
    return [f.result() for f in futures]


# ---------------------------------------------------------------------------
# Rate limit, visitors, events
# ---------------------------------------------------------------------------

def allow(key: str, cost: int, limit: int) -> bool:
    """Sliding window per visitor and kind ("proxy:<ip>", "ipr:<ip>")."""
    now = time.monotonic()
    with _hits_lock:
        q = _hits.setdefault(key, deque())
        while q and now - q[0] > WINDOW_SEC:
            q.popleft()
        if len(q) + cost > limit:
            return False
        q.extend([now] * cost)
        if len(_hits) > 5000:
            for k in [k for k, v in _hits.items() if not v or now - v[-1] > WINDOW_SEC]:
                _hits.pop(k, None)
        return True


def reset_limits() -> None:
    with _hits_lock:
        _hits.clear()


def visitor_id(ip: str) -> str:
    """A daily pseudonym: counts unique visitors without keeping their IP."""
    secret = settings.ADMIN_TOKEN or "proxybridge"
    return hashlib.sha256(f"{secret}|{date.today().isoformat()}|{ip}".encode()).hexdigest()[:16]


RETENTION_DAYS = 30


def purge_old(db) -> int:
    """Forget visitor addresses and proxies in the log after RETENTION_DAYS; the counts stay."""
    from datetime import timedelta
    from sqlalchemy import or_, update
    from .models import to_db, utcnow
    cutoff = to_db(utcnow() - timedelta(days=RETENTION_DAYS))
    n = db.execute(update(ToolEvent).where(ToolEvent.at < cutoff, or_(ToolEvent.ip.isnot(None), ToolEvent.target.isnot(None),
                                                                     ToolEvent.line.isnot(None)))
                   .values(ip=None, target=None, line=None)).rowcount
    db.commit()
    return n


def retention_worker(stop) -> None:
    from . import db as dbmod
    if stop.wait(120):
        return
    while True:
        try:
            with dbmod.SessionLocal() as s:
                n = purge_old(s)
            if n:
                logger.info("tool log: forgot addresses in %d old events", n)
        except Exception as exc:  # noqa: BLE001
            logger.warning("tool log purge failed: %s", exc)
        if stop.wait(6 * 3600):
            return


def log_event(db, tool: str, visitor: str, **fields) -> None:
    try:
        extra = fields.pop("extra", None)
        db.add(ToolEvent(tool=tool, visitor=visitor,
                         extra=json.dumps(extra, ensure_ascii=False)[:250] if extra else None, **fields))
        db.commit()
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        logger.warning("tool event not saved: %s", exc)
