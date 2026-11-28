using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.Net;
using System.Net.Http;
using System.Net.Http.Headers;
using System.Text.Json;
using System.Threading;
using System.Threading.Tasks;

namespace ProxyBridge.GUI.Services.Providers;

/// <summary>
/// ProxyLine API (https://proxyline.net/api/): IPv4 dedicated, IPv4 shared and IPv6 proxies rented for
/// a period, paid from the account balance in USD. The key goes in the API-KEY header. Every proxy has
/// separate HTTP and SOCKS5 ports on the same IP. The limit is 50 requests a minute.
/// </summary>
public sealed class ProxyLineClient
{
    public const string Id = "proxyline";
    public const string Name = "ProxyLine";
    public const string SignupUrl = "https://proxyline.net/?utm_source=proxybridge&utm_campaign=promo";
    public const string CabinetUrl = "https://panel.proxyline.net/";

    /// <summary>Rental periods the API accepts, in days.</summary>
    public static readonly int[] Periods = { 5, 10, 20, 30, 60, 90, 120, 150, 180, 210, 240, 270, 300, 330, 360 };

    private const string Base = "https://panel.proxyline.net/api/";
    private static readonly HttpClient Http = CreateHttp();
    private readonly string _key;

    public ProxyLineClient(string key) => _key = key.Trim();

    private static HttpClient CreateHttp()
    {
        var c = new HttpClient { Timeout = TimeSpan.FromSeconds(40) };
        c.DefaultRequestHeaders.Accept.Add(new MediaTypeWithQualityHeaderValue("application/json"));
        c.DefaultRequestHeaders.UserAgent.ParseAdd("ProxyBridge/" + LicenseService.AppVersion);
        return c;
    }

    private async Task<JsonElement> SendAsync(HttpMethod method, string path, List<KeyValuePair<string, string>>? args = null,
        CancellationToken ct = default)
    {
        var url = Base + path + "/";
        if (method == HttpMethod.Get && args is { Count: > 0 })
            url += "?" + string.Join("&", args.Select(kv => Uri.EscapeDataString(kv.Key) + "=" + Uri.EscapeDataString(kv.Value)));
        using var req = new HttpRequestMessage(method, url);
        req.Headers.Add("API-KEY", _key);
        // repeated keys (proxies=1&proxies=2) need a list, not a dictionary
        if (method != HttpMethod.Get) req.Content = new FormUrlEncodedContent(args ?? new());
        HttpResponseMessage resp;
        try
        {
            resp = await Http.SendAsync(req, ct).ConfigureAwait(false);
        }
        catch (OperationCanceledException) when (ct.IsCancellationRequested)
        {
            throw;
        }
        catch (Exception ex)
        {
            AppLog.Warn($"proxyline {path}: {ex.GetType().Name}");
            throw new ProviderException("network");
        }
        using (resp)
        {
            var text = await resp.Content.ReadAsStringAsync(ct).ConfigureAwait(false);
            JsonElement root;
            try
            {
                root = JsonDocument.Parse(text).RootElement.Clone();
            }
            catch (JsonException)
            {
                // the site is behind a web firewall that answers with an HTML page
                AppLog.Warn($"proxyline {path}: {(int)resp.StatusCode} not json");
                throw new ProviderException(resp.StatusCode == HttpStatusCode.TooManyRequests ? "rate_limit" : "blocked");
            }
            if (resp.IsSuccessStatusCode) return root;
            var msg = Message(root);
            AppLog.Warn($"proxyline {path}: {(int)resp.StatusCode} {msg}");
            if (resp.StatusCode is HttpStatusCode.Unauthorized or HttpStatusCode.Forbidden && msg.Contains("api key", StringComparison.OrdinalIgnoreCase))
                throw new ProviderException("bad_key");
            if (resp.StatusCode == HttpStatusCode.TooManyRequests) throw new ProviderException("rate_limit");
            if (msg.Contains("balance", StringComparison.OrdinalIgnoreCase) || msg.Contains("баланс", StringComparison.OrdinalIgnoreCase)
                || msg.Contains("funds", StringComparison.OrdinalIgnoreCase))
                throw new ProviderException("balance", msg);
            throw new ProviderException("api", msg);
        }
    }

    /// <summary>"detail", or the first message of a field error ({"country": ["..."]}).</summary>
    private static string Message(JsonElement root)
    {
        if (root.ValueKind == JsonValueKind.Object)
        {
            var d = Json.Str(root, "detail");
            if (d.Length > 0) return d;
            foreach (var p in root.EnumerateObject())
            {
                if (p.Value.ValueKind == JsonValueKind.String) return p.Value.GetString() ?? "";
                foreach (var e in Json.Items(p.Value))
                    if (e.ValueKind == JsonValueKind.String) return e.GetString() ?? "";
            }
        }
        if (root.ValueKind == JsonValueKind.Array)
            foreach (var e in root.EnumerateArray())
                if (e.ValueKind == JsonValueKind.String) return e.GetString() ?? "";
        return "";
    }

    public async Task<ProviderAccount> GetAccountAsync(CancellationToken ct = default)
    {
        var b = await SendAsync(HttpMethod.Get, "balance", ct: ct).ConfigureAwait(false);
        var lines = new List<(string, string)>();
        var partner = Json.Dec(b, "partner_balance");
        if (partner > 0) lines.Add(("providers.proxyline.partner_balance", "$" + partner.ToString("0.00", CultureInfo.InvariantCulture)));
        return new ProviderAccount { Balance = Json.Dec(b, "balance"), Currency = "USD", Lines = lines };
    }

    public async Task<List<ProviderCountry>> GetCountriesAsync(CancellationToken ct = default)
    {
        var r = await SendAsync(HttpMethod.Get, "countries", ct: ct).ConfigureAwait(false);
        return Json.Items(r)
            .Select(c => new ProviderCountry
            {
                Code = Json.Str(c, "code").ToUpperInvariant(),
                ApiName = Json.Str(c, "name"),
                Cities = Json.Items(Json.Prop(c, "cities")).Select(x => new ProviderGeo { Id = Json.Int(x, "id"), Name = Json.Str(x, "name") }).ToList(),
            })
            .Where(c => c.Code.Length == 2)
            .OrderBy(c => c.Name, StringComparer.CurrentCulture)
            .ToList();
    }

    /// <summary>type: ipv4 | shared | ipv6 -> the API's (type, ip_version).</summary>
    private static (string type, string version) Product(string product) => product switch
    {
        "shared" => ("shared", "4"),
        "ipv6" => ("dedicated", "6"),
        _ => ("dedicated", "4"),
    };

    private static List<KeyValuePair<string, string>> OrderArgs(string product, string country, int period, int quantity)
    {
        var (type, version) = Product(product);
        return new()
        {
            new("type", type),
            new("ip_version", version),
            new("country", country.ToLowerInvariant()),
            new("quantity", quantity.ToString(CultureInfo.InvariantCulture)),
            new("period", period.ToString(CultureInfo.InvariantCulture)),
        };
    }

    /// <summary>Price of an order in USD, before paying.</summary>
    public async Task<decimal> GetPriceAsync(string product, string country, int period, int quantity, CancellationToken ct = default)
    {
        var r = await SendAsync(HttpMethod.Post, "new-order-amount", OrderArgs(product, country, period, quantity), ct).ConfigureAwait(false);
        return Json.Dec(r, "amount");
    }

    /// <summary>Free IPs for the product in the country (the API caps the answer at 1000).</summary>
    public async Task<int> GetAvailableAsync(string product, string country, CancellationToken ct = default)
    {
        var (type, version) = Product(product);
        var r = await SendAsync(HttpMethod.Get, "ips-count", new()
        {
            new("type", type), new("ip_version", version), new("country", country.ToLowerInvariant()),
        }, ct).ConfigureAwait(false);
        return Json.Int(r, "count");
    }

    /// <summary>Buys proxies; the money is taken from the balance. Returns the new proxies.</summary>
    public async Task<List<ProviderProxy>> BuyAsync(string product, string country, int period, int quantity, CancellationToken ct = default)
    {
        var r = await SendAsync(HttpMethod.Post, "new-order", OrderArgs(product, country, period, quantity), ct).ConfigureAwait(false);
        return Json.Items(r).Select(Parse).Where(p => p.Host.Length > 0).ToList();
    }

    /// <summary>Extends the rent of the given proxies for period days, paid from the balance.</summary>
    public async Task<List<ProviderProxy>> RenewAsync(IEnumerable<string> ids, int period, CancellationToken ct = default)
    {
        var args = ids.Select(id => new KeyValuePair<string, string>("proxies", id)).ToList();
        args.Add(new("period", period.ToString(CultureInfo.InvariantCulture)));
        var r = await SendAsync(HttpMethod.Post, "renew", args, ct).ConfigureAwait(false);
        return Json.Items(r).Select(Parse).ToList();
    }

    /// <summary>Active proxies of the account (every page).</summary>
    public async Task<List<ProviderProxy>> GetProxiesAsync(CancellationToken ct = default)
    {
        var list = new List<ProviderProxy>();
        for (var offset = 0; offset < 20000; offset += 500)
        {
            var r = await SendAsync(HttpMethod.Get, "proxies", new()
            {
                new("status", "active"), new("limit", "500"), new("offset", offset.ToString(CultureInfo.InvariantCulture)),
            }, ct).ConfigureAwait(false);
            var page = Json.Items(Json.Prop(r, "results")).Select(Parse).Where(p => p.Host.Length > 0).ToList();
            list.AddRange(page);
            if (page.Count < 500 || Json.Str(r, "next").Length == 0) break;
        }
        return list;
    }

    private static ProviderProxy Parse(JsonElement p)
    {
        var version = Json.Int(p, "ip_version");
        var type = Json.Str(p, "type");
        // the API answers "1" for dedicated, other values for shared
        var dedicated = type is "1" or "dedicated";
        var kind = version == 6 ? "IPv6" : dedicated ? "IPv4" : "IPv4 Shared";
        var user = Json.Str(p, "username");
        if (user.Length == 0) user = Json.Str(p, "user");
        DateTime? end = DateTime.TryParse(Json.Str(p, "date_end"), CultureInfo.InvariantCulture,
            DateTimeStyles.AdjustToUniversal | DateTimeStyles.AssumeUniversal, out var d) ? d : null;
        return new ProviderProxy
        {
            Id = Json.Str(p, "id"),
            Host = Json.Str(p, "ip"),
            HttpPort = Json.Int(p, "port_http"),
            SocksPort = Json.Int(p, "port_socks5"),
            Login = user,
            Password = Json.Str(p, "password"),
            CountryCode = Json.Str(p, "country").ToUpperInvariant(),
            Kind = kind,
            ExpiresAt = end,
            Active = end == null || end > DateTime.UtcNow,
        };
    }
}
