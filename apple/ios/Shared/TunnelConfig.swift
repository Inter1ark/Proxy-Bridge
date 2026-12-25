import Foundation

/// A proxy the person added. The check result is what the Proxies screen shows.
struct ProxyItem: Codable, Identifiable, Hashable {
    var id: Int
    var url: String
    var label: String = ""
    var check: CheckInfo?

    var title: String { label.isEmpty ? hostPort : label }
    var hostPort: String {
        guard let u = URL(string: url), let h = u.host else { return url }
        return "\(h):\(u.port ?? 0)"
    }
    var kind: String { url.hasPrefix("http") ? "HTTP" : "SOCKS5" }
    var host: String { URL(string: url)?.host ?? "" }

    /// The same proxy with another protocol: only the scheme of the link changes.
    func url(kind: String) -> String {
        guard let r = url.range(of: "://") else { return url }
        return (kind == "HTTP" ? "http" : "socks5") + url[r.lowerBound...]
    }

    /// Address and login without the protocol and password, to recognise the same proxy after a change.
    static func endpoint(_ url: String) -> String {
        guard let u = URL(string: url) else { return url }
        return "\(u.user ?? "")@\((u.host ?? "").lowercased()):\(u.port ?? 0)"
    }
}

struct CheckInfo: Codable, Hashable {
    var ok: Bool
    var ip: String?
    var country: String?
    var country_code: String?
    var city: String?
    var ms: Int
    var udp: Bool
    var error: String?
    /// Why it failed: auth, timeout, refused, dns, reset, offline, bad (core-go/internal/check).
    var code: String?
}

/// Everything the tunnel needs. The app stores it in providerConfiguration; the extension
/// reads it at start. iOS has no per-app rules for consumer apps, so the whole phone goes
/// through the active proxy.
struct TunnelConfig: Codable {
    var proxies: [ProxyItem] = []
    var activeProxyId: Int = 0
    var udpMode: String = "auto"      // auto | block | direct
    var dnsViaProxy: Bool = true
    var nextId: Int = 1
    /// Proxy list sync with the other devices of the key (AppState.syncProxies): when each proxy was last
    /// changed on this phone (url -> ISO UTC) and the deleted proxies the server has not taken yet.
    /// Optional, so a config saved by an older version still decodes.
    var syncStamps: [String: String]?
    var syncDeleted: [String: String]?

    static let providerKey = "config"

    var active: ProxyItem? { proxies.first { $0.id == activeProxyId } ?? proxies.first }

    func encoded() -> Data? { try? JSONEncoder().encode(self) }
    static func decode(_ data: Data) -> TunnelConfig? { try? JSONDecoder().decode(TunnelConfig.self, from: data) }

    /// The start request of the core (core-go/session.go): one catch-all rule to the active proxy.
    /// proxyIP replaces the proxy host name: the extension resolves it before the tunnel takes
    /// over DNS, so the core never has to look it up itself.
    func requestJSON(proxyIP: String? = nil) -> String? {
        guard let p = active else { return nil }
        var url = p.url
        if let ip = proxyIP, var c = URLComponents(string: p.url) {
            c.host = ip
            url = c.string ?? p.url
        }
        let udp = udpMode == "block" ? "block" : (udpMode == "direct" ? "direct" : "proxy")
        let req: [String: Any] = [
            "proxies": [["id": p.id, "url": url]],
            "rules": [["process": "*", "action": "proxy", "proxy": p.id]],
            "udp": udp,
            "dns_via_proxy": dnsViaProxy,
            "dns": "1.1.1.1",
            "dns_proxy": p.id,
        ]
        guard let data = try? JSONSerialization.data(withJSONObject: req) else { return nil }
        return String(data: data, encoding: .utf8)
    }
}

/// What the extension answers to the app's status request.
struct TunnelStatus: Codable {
    var state: String      // starting | up | down | error
    var message: String?
    var up: Int64
    var down: Int64
}

enum TunnelMessage {
    static let status: UInt8 = 1
}
