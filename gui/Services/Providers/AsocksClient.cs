using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.Net;
using System.Net.Http;
using System.Net.Http.Headers;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Threading;
using System.Threading.Tasks;

namespace ProxyBridge.GUI.Services.Providers;

/// <summary>
/// ASocks API v2 (https://docs.asocks.com): pay-per-GB residential, mobile and corporate ports.
/// The key goes in the apiKey query parameter. Ports are login/password; one port serves HTTP and
/// SOCKS5. Responses are never logged as is: refresh links carry the key.
/// </summary>
public sealed class AsocksClient
{
    public const string Id = "asocks";
    public const string Name = "ASocks";
    public const string SignupUrl = "https://asocks.com/?c=3cN1t8";
    public const string CabinetUrl = "https://asocks.com/?c=3cN1t8";

    // PROXYBRIDGE_ASOCKS_API points the client at a local mock for tests and screenshots
    private static readonly string Base = (Environment.GetEnvironmentVariable("PROXYBRIDGE_ASOCKS_API") is { Length: > 0 } api
        ? api : "https://api.asocks.com").TrimEnd('/') + "/v2";
    private static readonly HttpClient Http = CreateHttp();
    private readonly string _key;

    public AsocksClient(string key) => _key = key.Trim();

    private static HttpClient CreateHttp()
    {
        var c = new HttpClient { Timeout = TimeSpan.FromSeconds(40) };
        c.DefaultRequestHeaders.Accept.Add(new MediaTypeWithQualityHeaderValue("application/json"));
        c.DefaultRequestHeaders.UserAgent.ParseAdd("ProxyBridge/" + LicenseService.AppVersion);
        return c;
    }

    private async Task<JsonElement> SendAsync(HttpMethod method, string path, IEnumerable<KeyValuePair<string, string>>? query = null,
        JsonObject? body = null, CancellationToken ct = default)
    {
        var q = new List<string> { "apiKey=" + Uri.EscapeDataString(_key) };
        if (query != null)
            q.AddRange(query.Select(kv => Uri.EscapeDataString(kv.Key) + "=" + Uri.EscapeDataString(kv.Value)));
        using var req = new HttpRequestMessage(method, Base + path + "?" + string.Join("&", q));
        if (body != null) req.Content = new StringContent(body.ToJsonString(), Encoding.UTF8, "application/json");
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
            AppLog.Warn($"asocks {path}: {ex.GetType().Name}");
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
                AppLog.Warn($"asocks {path}: {(int)resp.StatusCode} not json");
                throw new ProviderException(resp.StatusCode == HttpStatusCode.TooManyRequests ? "rate_limit" : "blocked");
            }
            var failed = root.ValueKind == JsonValueKind.Object && root.TryGetProperty("success", out var s) && s.ValueKind == JsonValueKind.False;
            if (resp.IsSuccessStatusCode && !failed) return root;

            var msg = Message(root);
            AppLog.Warn($"asocks {path}: {(int)resp.StatusCode} {msg}");
            if (resp.StatusCode == HttpStatusCode.Unauthorized || resp.StatusCode == HttpStatusCode.Forbidden) throw new ProviderException("bad_key");
            if (resp.StatusCode == HttpStatusCode.TooManyRequests) throw new ProviderException("rate_limit");
            if (msg.Contains("balance", StringComparison.OrdinalIgnoreCase)) throw new ProviderException("balance", msg);
            throw new ProviderException("api", msg);
        }
    }

    /// <summary>"message" of an error, or the first field error of a 422.</summary>
    private static string Message(JsonElement root)
    {
        var msg = Json.Str(root, "message");
        var errors = Json.Prop(root, "errors");
        if (errors.ValueKind == JsonValueKind.Object)
            foreach (var p in errors.EnumerateObject())
                foreach (var e in Json.Items(p.Value))
                    if (e.ValueKind == JsonValueKind.String) return e.GetString() ?? msg;
        return msg;
    }

    public async Task<ProviderAccount> GetAccountAsync(CancellationToken ct = default)
    {
        var b = await SendAsync(HttpMethod.Get, "/user/balance", ct: ct).ConfigureAwait(false);
        var lines = new List<(string, string)>();
        var traffic = Json.Dec(b, "balance_traffic");
        if (traffic > 0) lines.Add(("providers.asocks.traffic_left", traffic.ToString("0.##", CultureInfo.InvariantCulture) + " GB"));
        var hold = Json.Dec(b, "balance_hold");
        if (hold > 0) lines.Add(("providers.asocks.hold", "$" + hold.ToString("0.00", CultureInfo.InvariantCulture)));
        var tariff = "";
        try
        {
            var plan = Json.Prop(await SendAsync(HttpMethod.Get, "/plan/info", ct: ct).ConfigureAwait(false), "message");
            tariff = Json.Str(plan, "tariffName");
            if (tariff.Length == 0) tariff = Json.Str(plan, "tariff");
        }
        catch (ProviderException ex) when (ex.Code is "api" or "blocked")
        {
            // plan info is optional
        }
        return new ProviderAccount { Balance = Json.Dec(b, "balance"), Currency = "USD", Lines = lines, Tariff = tariff };
    }

    public async Task<List<ProviderCountry>> GetCountriesAsync(CancellationToken ct = default)
    {
        var r = await SendAsync(HttpMethod.Get, "/dir/countries", ct: ct).ConfigureAwait(false);
        return Json.Items(Json.Prop(r, "countries"))
            .Select(c => new ProviderCountry { Id = Json.Int(c, "id"), Code = Json.Str(c, "code").ToUpperInvariant(), ApiName = Json.Str(c, "name") })
            .Where(c => c.Code.Length == 2 && c.Id > 0)
            .OrderBy(c => c.Name, StringComparer.CurrentCulture)
            .ToList();
    }

    public async Task<List<ProviderGeo>> GetStatesAsync(int countryId, CancellationToken ct = default)
    {
        var r = await SendAsync(HttpMethod.Get, "/dir/states", new Dictionary<string, string> { ["countryId"] = countryId.ToString(CultureInfo.InvariantCulture) }, ct: ct).ConfigureAwait(false);
        return Json.Items(Json.Prop(r, "states"))
            .Select(s => new ProviderGeo { Id = Json.Int(s, "id"), Name = Json.Str(s, "name") })
            .Where(s => s.Name.Length > 0).OrderBy(s => s.Name, StringComparer.CurrentCulture).ToList();
    }

    public async Task<List<ProviderGeo>> GetCitiesAsync(int countryId, int stateId, CancellationToken ct = default)
    {
        var r = await SendAsync(HttpMethod.Get, "/dir/cities", new Dictionary<string, string>
        {
            ["countryId"] = countryId.ToString(CultureInfo.InvariantCulture),
            ["stateId"] = stateId.ToString(CultureInfo.InvariantCulture)
        }, ct: ct).ConfigureAwait(false);
        return Json.Items(Json.Prop(r, "cities"))
            .Where(c => Json.Int(c, "dir_state_id") is var s && (s == 0 || s == stateId))
            .Select(c => new ProviderGeo { Id = Json.Int(c, "id"), Name = Json.Str(c, "name") })
            .Where(c => c.Name.Length > 0).OrderBy(c => c.Name, StringComparer.CurrentCulture).ToList();
    }

    /// <summary>All ports of the account (every page).</summary>
    public async Task<List<ProviderProxy>> GetProxiesAsync(CancellationToken ct = default)
    {
        var list = new List<ProviderProxy>();
        for (var page = 1; page <= 50; page++)
        {
            var r = await SendAsync(HttpMethod.Get, "/proxy/ports", new Dictionary<string, string>
            {
                ["page"] = page.ToString(CultureInfo.InvariantCulture),
                ["per_page"] = "100"
            }, ct: ct).ConfigureAwait(false);
            var msg = Json.Prop(r, "message");
            foreach (var p in Json.Items(Json.Prop(msg, "proxies")))
            {
                var proxy = Json.Str(p, "proxy");
                var cut = proxy.LastIndexOf(':');
                if (cut <= 0 || !int.TryParse(proxy[(cut + 1)..], out var port)) continue;
                list.Add(new ProviderProxy
                {
                    Id = Json.Str(p, "id"),
                    Host = proxy[..cut],
                    HttpPort = port,
                    SocksPort = port,
                    Login = Json.Str(p, "login"),
                    Password = Json.Str(p, "password"),
                    CountryCode = Json.Str(p, "countryCode").ToUpperInvariant(),
                    City = Json.Str(p, "cityName"),
                    Kind = KindText(Json.Int(p, "proxy_type_id")),
                });
            }
            var pages = Json.Int(Json.Prop(msg, "pagination"), "pageCount");
            if (page >= pages) break;
        }
        return list;
    }

    private static string KindText(int proxyType) => proxyType switch
    {
        1 => I18n.T("providers.asocks.kind.residential"),
        3 => I18n.T("providers.asocks.kind.mobile"),
        4 => I18n.T("providers.asocks.kind.corporate"),
        _ => I18n.T("providers.asocks.kind.mixed"),
    };

    /// <summary>
    /// Creates ports paid by traffic from the balance. kind: residential | mobile | corporate.
    /// rotation: static | interval (ttl minutes) | request. State and city are names, or null for any.
    /// </summary>
    public async Task<List<ProviderProxy>> CreateAsync(string countryCode, string? state, string? city, string kind,
        string rotation, int ttlMinutes, int count, bool udp, CancellationToken ct = default)
    {
        var body = new JsonObject
        {
            ["country_code"] = countryCode.ToUpperInvariant(),
            ["state"] = string.IsNullOrEmpty(state) ? null : state,
            ["city"] = string.IsNullOrEmpty(city) ? null : city,
            ["type_id"] = rotation == "static" ? 1 : 3,
            ["proxy_type_id"] = kind switch { "mobile" => 3, "corporate" => 4, _ => 1 },
            ["server_port_type_id"] = 1,
            ["count"] = Math.Clamp(count, 1, 50),
            ["name"] = "ProxyBridge",
        };
        if (rotation == "interval") body["ttl"] = Math.Clamp(ttlMinutes, 1, 1440);
        if (udp) body["udp_support"] = true;
        var r = await SendAsync(HttpMethod.Post, "/proxy/create-port", body: body, ct: ct).ConfigureAwait(false);
        var data = Json.Prop(r, "data");
        var items = data.ValueKind == JsonValueKind.Array ? data.EnumerateArray().ToList()
            : data.ValueKind == JsonValueKind.Object ? new List<JsonElement> { data } : new List<JsonElement>();
        return items.Select(p => new ProviderProxy
        {
            Id = Json.Str(p, "id"),
            Host = Json.Str(p, "server"),
            HttpPort = Json.Int(p, "port"),
            SocksPort = Json.Int(p, "port"),
            Login = Json.Str(p, "login"),
            Password = Json.Str(p, "password"),
            CountryCode = Json.Str(p, "country_code").ToUpperInvariant(),
            City = Json.Str(p, "city"),
            Kind = KindText(kind switch { "mobile" => 3, "corporate" => 4, _ => 1 }),
        }).Where(p => p.Host.Length > 0 && p.SocksPort > 0).ToList();
    }
}
