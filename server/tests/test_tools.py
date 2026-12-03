"""Site tools: proxy checker parsing and guards, the IP check, and their admin statistics."""

import pytest

from app import tools
from app.models import ToolEvent


@pytest.fixture(autouse=True)
def fresh_limits():
    tools.reset_limits()
    yield
    tools.reset_limits()


@pytest.mark.parametrize("line, expected", [
    ("1.2.3.4:1080", ("socks5", "1.2.3.4", 1080, "", "", False)),
    ("1.2.3.4:8080:user:pa:ss", ("socks5", "1.2.3.4", 8080, "user", "pa:ss", False)),
    ("1.2.3.4:8080:secret", ("socks5", "1.2.3.4", 8080, "", "secret", False)),
    ("http://u:p@proxy.example.com:3128", ("http", "proxy.example.com", 3128, "u", "p", True)),
    ("socks5://u%40x:p@[2001:db8::1]:1080/", ("socks5", "2001:db8::1", 1080, "u@x", "p", True)),
    ("1.2.3.4:1080@user:pass", ("socks5", "1.2.3.4", 1080, "user", "pass", False)),
])
def test_parse_formats(line, expected):
    p = tools.parse_proxy(line)
    assert (p.type, p.host, p.port, p.user, p.password, p.explicit) == expected


@pytest.mark.parametrize("line", ["", "1.2.3.4", "1.2.3.4:0", "1.2.3.4:99999", "ftp://1.2.3.4:21", "a b:1"])
def test_parse_rejects(line):
    assert tools.parse_proxy(line) is None


def test_mask_hides_password():
    p = tools.parse_proxy("1.2.3.4:8080:longuser:secret")
    assert tools.mask(p) == "lo…:••••@1.2.3.4:8080"
    assert "secret" not in tools.mask(p)


@pytest.mark.parametrize("ip, ok", [("8.8.8.8", True), ("127.0.0.1", False), ("10.1.2.3", False), ("192.168.0.5", False),
                                    ("169.254.169.254", False), ("100.64.0.1", False), ("::1", False),
                                    ("::ffff:10.0.0.1", False), ("224.0.0.1", False), ("0.0.0.0", False)])
def test_is_public(ip, ok):
    assert tools.is_public(ip) is ok


def test_private_proxy_is_never_contacted(monkeypatch):
    called = []
    monkeypatch.setattr(tools, "_http_probe", lambda *a, **k: called.append(a) or {"ok": True})
    r = tools.check_one("127.0.0.1:1080")
    assert r["ok"] is False and r["error"] == "blocked_address" and not called
    r = tools.check_one("localhost:8080:u:p")
    assert r["error"] == "blocked_address" and not called


def test_own_server_is_blocked(monkeypatch):
    monkeypatch.setenv("TOOLS_BLOCK_IPS", "8.8.4.4")
    assert tools.is_public("8.8.4.4") is False


def test_check_one_flow(monkeypatch):
    monkeypatch.setattr(tools, "resolve", lambda host, port: "203.0.113.7")
    monkeypatch.setattr(tools, "detect_type", lambda ip, port, p: "socks5")
    monkeypatch.setattr(tools, "proxy_latency", lambda ip, port, tries=3: 42)
    monkeypatch.setattr(tools, "_http_probe", lambda t, ip, port, p, lang: {
        "ok": True, "ms": 420, "ip": "198.51.100.9", "country_code": "DE", "country": "Германия", "city": "Франкфурт"})
    monkeypatch.setattr(tools, "udp_probe", lambda ip, port, p: {"udp": True, "udp_ip": "198.51.100.9"})
    monkeypatch.setattr(tools, "blacklists", lambda ip: [{"name": "Spamhaus", "state": "clean"}, {"name": "SpamCop", "state": "listed"}])
    r = tools.check_one("proxy.example.com:1080:user:pw")
    assert r["ok"] and r["type"] == "socks5" and r["udp"] is True and r["country_code"] == "DE"
    assert r["clean"]["score"] == 85 and r["clean"]["verdict"] == "warn" and r["clean"]["listed"] == 1
    assert r["input"] == "us…:••••@proxy.example.com:1080"
    # A forced type skips detection; HTTP proxies do not relay UDP.
    r = tools.check_one("proxy.example.com:3128", forced="http")
    assert r["type"] == "http" and r["udp"] is False


def test_stun_parse():
    req, tid = tools._stun_request()
    xor_ip = bytes(b ^ m for b, m in zip(bytes([198, 51, 100, 9]), b"\x21\x12\xA4\x42"))
    attr = (0x0020).to_bytes(2, "big") + (8).to_bytes(2, "big") + bytes([0, 1, 0, 0]) + xor_ip
    body = b"\x01\x01" + len(attr).to_bytes(2, "big") + b"\x21\x12\xA4\x42" + tid + attr
    packet = bytes([0, 0, 0, 1, 1, 2, 3, 4, 0, 53]) + body
    assert tools._parse_stun(packet, tid) == "198.51.100.9"
    assert tools._parse_stun(packet, b"x" * 12) is None


def test_proxy_check_endpoint_logs_without_secrets(client, db_session, monkeypatch):
    monkeypatch.setattr(tools, "check_one", lambda line, forced, lang: {
        "input": "masked", "ok": line.startswith("1."), "type": "http", "error": None if line.startswith("1.") else "timeout",
        "country_code": "NL", "ms": 300, "udp": False})
    r = client.post("/api/tools/proxy-check", json={"proxies": "1.2.3.4:80:user:topsecret\n5.6.7.8:80\n\n1.2.3.4:80:user:topsecret"},
                    headers={"X-Real-IP": "203.0.113.50"})
    assert r.status_code == 200 and len(r.json()["results"]) == 2
    events = db_session.query(ToolEvent).filter_by(tool="proxy").all()
    assert sorted(e.ok for e in events) == [False, True]
    assert all("topsecret" not in (e.extra or "") and e.visitor for e in events)
    assert {e.code for e in events} == {None, "timeout"}


def test_proxy_check_limits(client, monkeypatch):
    monkeypatch.setattr(tools, "check_one", lambda line, forced, lang: {"input": "m", "ok": True})
    too_many = "\n".join(f"1.2.3.{i}:80" for i in range(tools.MAX_LINES + 1))
    assert client.post("/api/tools/proxy-check", json={"proxies": too_many}).json()["error"] == "too_many"
    assert client.post("/api/tools/proxy-check", json={"proxies": " "}).json()["error"] == "empty"
    ten = "\n".join(f"1.2.3.{i}:80" for i in range(10))
    for _ in range(tools.MAX_PROXIES_PER_WINDOW // 10):
        assert client.post("/api/tools/proxy-check", json={"proxies": ten}, headers={"X-Real-IP": "203.0.113.9"}).status_code == 200
    r = client.post("/api/tools/proxy-check", json={"proxies": "9.9.9.9:80"}, headers={"X-Real-IP": "203.0.113.9"})
    assert r.status_code == 429 and r.json()["error"] == "rate_limited"
    # Another visitor is not affected.
    assert client.post("/api/tools/proxy-check", json={"proxies": "9.9.9.9:80"}, headers={"X-Real-IP": "203.0.113.10"}).status_code == 200


def test_ip_endpoint_and_report(client, db_session, monkeypatch):
    monkeypatch.setattr("app.geoip.lookup", lambda ip, lang="ru": {"country_code": "DE", "country": "Германия", "city": "Berlin"})
    r = client.get("/api/tools/ip", headers={"X-Real-IP": "198.51.100.20", "X-Forwarded-For": "10.0.0.5, 198.51.100.20",
                                             "Via": "1.1 squid", "User-Agent": "UA-test"})
    d = r.json()
    assert d["ip"] == "198.51.100.20" and d["country_code"] == "DE" and d["user_agent"] == "UA-test"
    assert d["proxy_headers"] == {"via": "1.1 squid", "x-forwarded-for": "10.0.0.5"}
    assert r.headers["cache-control"] == "no-store"
    r = client.post("/api/tools/ip/report", json={"webrtc": "other", "tz": "match", "ipv6": "none", "lang": "bogus"},
                    headers={"X-Real-IP": "198.51.100.20"})
    assert r.json()["ok"] is True
    ev = db_session.query(ToolEvent).filter_by(tool="ip_report").one()
    assert ev.ok is False and "bogus" not in ev.extra


def test_admin_tools_stats(client, db_session, admin_headers):
    db_session.add_all([
        ToolEvent(tool="proxy", visitor="a", ok=True, ptype="socks5", country="DE", ms=300, udp=True),
        ToolEvent(tool="proxy", visitor="a", ok=False, ptype="http", code="auth_failed"),
        ToolEvent(tool="proxy", visitor="b", ok=True, ptype="http", country="DE", ms=500, udp=False),
        ToolEvent(tool="ip", visitor="c", ok=True, country="RU"),
        ToolEvent(tool="ip_report", visitor="c", ok=False, extra='{"webrtc": "other", "tz": "match"}'),
    ])
    db_session.commit()
    assert client.get("/api/admin/tools").status_code in (401, 403)
    d = client.get("/api/admin/tools?days=7", headers=admin_headers).json()
    assert len(d["days"]) == 7 and d["days"][-1]["proxy"] == 3 and d["days"][-1]["proxy_visitors"] == 2
    p = d["proxy"]
    assert p["total"] == 3 and p["ok"] == 2 and p["udp_yes"] == 1 and p["types"] == {"socks5": 1, "http": 2}
    assert p["errors"][0]["code"] == "auth_failed" and p["countries"][0] == {"code": "DE", "count": 2}
    assert d["ip"]["total"] == 1 and d["ip_report"]["webrtc"] == {"other": 1}


def test_cleanliness_score(monkeypatch):
    monkeypatch.setattr(tools, "blacklists", lambda ip: [{"name": "Spamhaus", "state": "listed"}, {"name": "DroneBL", "state": "listed"},
                                                         {"name": "PSBL", "state": "policy"}, {"name": "s5h", "state": "error"}])
    c = tools.cleanliness("198.51.100.1", {"proxy": True, "hosting": True})
    assert c["score"] == 5 and c["verdict"] == "bad" and c["listed"] == 2 and c["checked"] == 3 and c["proxy"] is True
    monkeypatch.setattr(tools, "blacklists", lambda ip: [])
    assert tools.cleanliness("2001:db8::1", {})["verdict"] == "clean"


def test_dnsbl_answers(monkeypatch):
    answers = {"9.100.51.198.zen.spamhaus.org": ["127.0.0.11"], "9.100.51.198.bl.spamcop.net": ["127.0.0.2"],
               "9.100.51.198.b.barracudacentral.org": ["127.255.255.254"], "9.100.51.198.dnsbl.dronebl.org": None,
               "8.100.51.198.zen.spamhaus.org": ["127.0.0.11", "127.0.0.4"]}
    monkeypatch.setattr(tools, "_dns_a", lambda name, server, timeout: answers.get(name, []))
    states = {x["name"]: x["state"] for x in tools.blacklists("198.51.100.9")}
    assert states["Spamhaus"] == "policy" and states["SpamCop"] == "listed" and states["Barracuda"] == "error"
    assert states["DroneBL"] == "error" and states["PSBL"] == "clean"
    assert {x["name"]: x["state"] for x in tools.blacklists("198.51.100.8")}["Spamhaus"] == "listed"
    assert tools.blacklists("2001:db8::1") == []


def test_log_keeps_proxy_without_password(client, db_session, admin_headers, monkeypatch):
    from app import admin_auth
    admin_auth._admin_ip_seen.clear()
    monkeypatch.setattr(tools, "check_one", lambda line, forced, lang: {
        "input": "m", "ok": True, "type": "socks5", "ip": "198.51.100.9", "country_code": "DE", "ms": 300, "udp": True,
        "kind": "hosting", "clean": {"score": 85, "verdict": "warn", "listed": 1}})
    r = client.post("/api/tools/proxy-check", json={"proxies": "proxy.example.com:1080:bob:hunter2\nsocks5://al:pw@9.9.9.9:1080"},
                    headers={"X-Real-IP": "203.0.113.50"})
    assert r.status_code == 200
    rows = db_session.query(ToolEvent).filter_by(tool="proxy").order_by(ToolEvent.id).all()
    assert [e.target for e in rows] == ["bob@proxy.example.com:1080", "socks5://al@9.9.9.9:1080"]
    assert all("hunter2" not in (e.target or "") + (e.extra or "") and e.ip == "203.0.113.50" for e in rows)
    assert rows[0].line == "proxy.example.com:1080:bob:hunter2"
    assert rows[0].exit_ip == "198.51.100.9" and rows[0].score == 85 and rows[0].kind == "hosting"
    client.get("/api/tools/ip", headers={"X-Real-IP": "203.0.113.60"})
    client.post("/api/tools/ip/report", json={"webrtc": "other", "tz": "match", "ipv6": "none"}, headers={"X-Real-IP": "203.0.113.60"})

    d = client.get("/api/admin/tools/events?tool=proxy", headers=admin_headers).json()
    assert d["total"] == 2 and d["items"][0]["proxy"] == "socks5://al@9.9.9.9:1080" and d["items"][0]["ip"] == "203.0.113.50"
    assert d["items"][0]["line"] == "socks5://al:pw@9.9.9.9:1080"
    d = client.get("/api/admin/tools/events?tool=ip", headers=admin_headers).json()
    assert d["items"][0]["ip"] == "203.0.113.60" and d["items"][0]["webrtc"] == "other" and d["items"][0]["tz"] == "match"

    # The admin works from 203.0.113.50: with exclude_test those checks disappear.
    admin_auth._admin_ip_seen.clear()
    client.get("/api/admin/tools", headers={**admin_headers, "X-Real-IP": "203.0.113.50"})
    d = client.get("/api/admin/tools/events?tool=proxy&exclude_test=true", headers=admin_headers).json()
    assert d["total"] == 0
    assert client.get("/api/admin/tools?exclude_test=true", headers=admin_headers).json()["proxy"]["total"] == 0
    assert client.get("/api/admin/tools/events?tool=ip&exclude_test=true", headers=admin_headers).json()["total"] == 1


def test_purge_forgets_addresses(db_session):
    from datetime import timedelta
    from app.models import to_db, utcnow
    db_session.add_all([ToolEvent(tool="ip", visitor="v", ip="203.0.113.1", target="Org", line="1.2.3.4:80:u:p", at=to_db(utcnow() - timedelta(days=31))),
                        ToolEvent(tool="ip", visitor="v", ip="203.0.113.2", at=to_db(utcnow() - timedelta(days=2)))])
    db_session.commit()
    assert tools.purge_old(db_session) == 1
    db_session.expire_all()
    assert sorted((e.ip or "") for e in db_session.query(ToolEvent)) == ["", "203.0.113.2"]
