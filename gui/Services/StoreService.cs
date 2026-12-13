using System;
using System.Globalization;
using System.Collections.Generic;
using System.Linq;
using System.Net.Http;
using System.Net.Http.Headers;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Threading;
using System.Threading.Tasks;

namespace ProxyBridge.GUI.Services;

/// <summary>Error from the store API: Code is the server error code (or "network").</summary>
public sealed class StoreException : Exception
{
    public string Code { get; }
    public StoreException(string code) : base(code) { Code = code; }
}

public sealed class StoreCountry
{
    public string Code { get; init; } = "";
    public string Ru { get; init; } = "";
    public string En { get; init; } = "";
    public int Id { get; init; }
    public string Name => I18n.Instance.Language == "en" ? En : Ru;
}

public sealed class StoreGeo
{
    public int Id { get; init; }
    public string Name { get; init; } = "";
}

/// <summary>A term of a dedicated proxy (static residential or datacenter): months, price and the countries in stock for it.</summary>
public sealed class StoreIspTerm
{
    public int Months { get; init; }
    public int Days { get; init; }
    public int PriceRub { get; init; }
    public int PriceRubMonth { get; init; }
    public List<string> Countries { get; init; } = new();
}

public sealed class StoreCatalog
{
    public int IspPriceRubMonth { get; init; }
    public List<StoreIspTerm> IspTerms { get; init; } = new();
    public List<StoreCountry> IspCountries { get; init; } = new();
    public bool HasIsp => IspTerms.Count > 0 && IspCountries.Count > 0;

    public int DcPriceRubMonth { get; init; }
    public List<StoreIspTerm> DcTerms { get; init; } = new();
    public List<StoreCountry> DcCountries { get; init; } = new();
    public bool HasDc => DcTerms.Count > 0 && DcCountries.Count > 0;

    public Dictionary<string, double> GbPriceRub { get; init; } = new();
    public int MinGb { get; init; } = 1;
    public int MaxGb { get; init; } = 100;
    public int TtlMax { get; init; } = 1440;
    public List<StoreCountry> TrafficCountries { get; init; } = new();
    public bool HasTraffic => TrafficCountries.Count > 0 && GbPriceRub.Count > 0;
}

public sealed class StoreProxyInfo
{
    public int Id { get; init; }
    public string Kind { get; init; } = "";          // dc | isp | traffic
    public string Status { get; init; } = "";        // provisioning | active | exhausted | expired
    public string Type { get; init; } = "";          // mobile | residential | datacenter
    public StoreCountry Country { get; init; } = new();
    public string? State { get; init; }
    public string? City { get; init; }
    public string? Rotation { get; init; }
    public int? Ttl { get; init; }
    public int? GbTotal { get; init; }
    public double? GbUsed { get; init; }
    public DateTime? ExpiresAt { get; init; }
    public bool RenewPending { get; init; }
    public bool CanRenew { get; init; }
    public bool CanTopup { get; init; }
    public bool CanRefreshIp { get; init; }
    public string Host { get; init; } = "";
    public int Port { get; init; }
    public string Login { get; init; } = "";
    public string Password { get; init; } = "";

    public bool IsReady => Host.Length > 0 && Port > 0;

    /// <summary>Connection string for the proxy list (SOCKS5 works on every store proxy).</summary>
    public string ProxyUrl => $"socks5://{Uri.EscapeDataString(Login)}:{Uri.EscapeDataString(Password)}@{Host}:{Port}";
}

public sealed class StoreOrderStatus
{
    public string Token { get; init; } = "";
    public string State { get; init; } = "";         // pending | processing | done | failed | canceled
    public int AmountRub { get; init; }
    public bool Refunded { get; init; }
    public StoreProxyInfo? Proxy { get; init; }
    /// <summary>The number of an SMS order (product "sms"), once bought.</summary>
    public SmsNumberInfo? Sms { get; init; }
}

/// <summary>Numbers for SMS codes (owner, 13.12): one service (Claude, ChatGPT) and its number kinds.</summary>
public sealed class SmsServiceInfo
{
    public string Id { get; init; } = "";
    public string Title { get; init; } = "";
    public string Maker { get; init; } = "";
    public List<SmsTypeInfo> Types { get; init; } = new();
}

public sealed class SmsTypeInfo
{
    public string Id { get; init; } = "";          // sim | virtual
    public string Title { get; init; } = "";
    public string TitleEn { get; init; } = "";
    public bool Available { get; init; }
    public int PriceRub { get; init; }
}

public sealed class SmsNumberInfo
{
    public int Id { get; init; }
    public string Service { get; init; } = "";
    public string ServiceTitle { get; init; } = "";
    public string Type { get; init; } = "";
    public string Phone { get; init; } = "";
    public string Status { get; init; } = "";      // pending | waiting | received | canceled | expired | failed
    public List<string> Codes { get; init; } = new();
    public string Message { get; init; } = "";
    public DateTime? ExpiresAt { get; init; }
    public bool CanCancel { get; init; }
    public bool Refunded { get; init; }
    public int AmountRub { get; init; }
    public bool IsLive => Status is "pending" or "waiting" || (Status == "received" && ExpiresAt is { } e && e > DateTime.UtcNow.AddMinutes(-10));
}

/// <summary>
/// Client of the in-app proxy store (server side: /api/store). Every call carries the license key
/// and the device id; vendor keys never leave the server.
/// </summary>
public sealed class StoreService
{
    public static StoreService Instance { get; } = new();

    private static readonly HttpClient Http = CreateHttpClient();
    private readonly string _base;

    private StoreService()
    {
        var lic = LicenseService.Instance.ApiBase;
        _base = lic.EndsWith("/license", StringComparison.OrdinalIgnoreCase)
            ? lic[..^"/license".Length] + "/store"
            : lic.TrimEnd('/') + "/../store";
    }

    private static HttpClient CreateHttpClient()
    {
        var client = new HttpClient { Timeout = TimeSpan.FromSeconds(40) };
        client.DefaultRequestHeaders.Accept.Add(new MediaTypeWithQualityHeaderValue("application/json"));
        client.DefaultRequestHeaders.UserAgent.ParseAdd("ProxyBridge/" + LicenseService.AppVersion);
        return client;
    }

    private async Task<JsonObject> PostAsync(string path, JsonObject body, CancellationToken ct = default)
    {
        var state = LicenseService.Instance.GetCachedState();
        body["key"] = state.Key;
        body["hwid"] = LicenseService.Instance.GetHwid();
        using var content = new StringContent(body.ToJsonString(), Encoding.UTF8, "application/json");
        HttpResponseMessage response;
        try
        {
            response = await Http.PostAsync(_base + path, content, ct).ConfigureAwait(false);
        }
        catch (OperationCanceledException) when (ct.IsCancellationRequested)
        {
            throw;
        }
        catch (Exception ex)
        {
            AppLog.Warn($"store {path}: {ex.GetType().Name}");
            throw new StoreException("network");
        }
        using (response)
        {
            JsonObject? json = null;
            try
            {
                var text = await response.Content.ReadAsStringAsync(ct).ConfigureAwait(false);
                json = JsonNode.Parse(text) as JsonObject;
            }
            catch (JsonException)
            {
            }
            if (!response.IsSuccessStatusCode || json == null || json["ok"]?.GetValue<bool>() != true)
            {
                var code = json?["error"]?.GetValue<string>() ?? "server";
                AppLog.Warn($"store {path}: {(int)response.StatusCode} {code}");
                throw new StoreException(code);
            }
            return json;
        }
    }

    /// <summary>
    /// Tells the server what the user does in the proxy-providers section (statistics for the owner):
    /// "open", "connect", "cabinet" or "disconnect", with the balance the provider reported. Fire and forget.
    /// </summary>
    public void ReportProviderEvent(string provider, string evt, Providers.ProviderAccount? account = null, int? proxies = null)
    {
        _ = Task.Run(async () =>
        {
            try
            {
                var body = new JsonObject
                {
                    ["provider"] = provider,
                    ["event"] = evt,
                    ["app_version"] = LicenseService.AppVersion,
                };
                if (account != null)
                {
                    body["balance"] = (double)account.Balance;
                    body["currency"] = account.Currency;
                    body["tariff"] = account.Tariff;
                }
                if (proxies != null) body["proxies"] = proxies.Value;
                await PostAsync("/provider-event", body).ConfigureAwait(false);
            }
            catch (Exception)
            {
                // statistics only: never bother the user
            }
        });
    }

    private static string Str(JsonNode? n) => n is JsonValue v && v.TryGetValue<string>(out var s) ? s : "";
    private static int Int(JsonNode? n) => n is JsonValue v && v.TryGetValue<int>(out var i) ? i : 0;
    private static int? IntN(JsonNode? n) => n is JsonValue v && v.TryGetValue<int>(out var i) ? i : null;
    private static double? Dbl(JsonNode? n) => n is JsonValue v && v.TryGetValue<double>(out var d) ? d : null;
    private static bool Bool(JsonNode? n) => n is JsonValue v && v.TryGetValue<bool>(out var b) && b;

    private static StoreCountry Country(JsonNode? n) => new()
    {
        Code = Str(n?["code"]),
        Ru = Str(n?["ru"]),
        En = Str(n?["en"]),
        Id = Int(n?["id"])
    };

    private static List<StoreCountry> Countries(JsonNode? arr)
    {
        var list = new List<StoreCountry>();
        if (arr is JsonArray a)
            foreach (var c in a) list.Add(Country(c));
        return list;
    }

    public async Task<StoreCatalog> GetCatalogAsync(CancellationToken ct = default)
    {
        var j = await PostAsync("/catalog", new JsonObject(), ct).ConfigureAwait(false);
        var dc = j["dc"] as JsonObject;
        var tr = j["traffic"] as JsonObject;
        var isp = j["isp"] as JsonObject;
        var terms = Terms(isp?["terms"]);
        var dcCountries = Countries(dc?["countries"]);
        var dcTerms = Terms(dc?["terms"]);
        // a server before terms for the dedicated proxy sent one 30-day price: read it as a one-month term
        if (dcTerms.Count == 0 && Int(dc?["price_rub"]) > 0)
            dcTerms.Add(new StoreIspTerm { Months = 1, Days = Int(dc?["days"]), PriceRub = Int(dc?["price_rub"]),
                PriceRubMonth = Int(dc?["price_rub"]), Countries = dcCountries.Select(c => c.Code).ToList() });
        var prices = new Dictionary<string, double>();
        if (tr?["gb_price_rub"] is JsonObject p)
            foreach (var kv in p)
                if (Dbl(kv.Value) is double d) prices[kv.Key] = d;
        return new StoreCatalog
        {
            IspPriceRubMonth = Int(isp?["price_rub_month"]),
            IspTerms = terms,
            IspCountries = Countries(isp?["countries"]),
            DcPriceRubMonth = Int(dc?["price_rub_month"]) > 0 ? Int(dc?["price_rub_month"]) : Int(dc?["price_rub"]),
            DcTerms = dcTerms,
            DcCountries = dcCountries,
            GbPriceRub = prices,
            MinGb = Math.Max(1, Int(tr?["min_gb"])),
            MaxGb = Math.Max(1, Int(tr?["max_gb"])),
            TtlMax = Math.Max(1, Int(tr?["ttl_max"])),
            TrafficCountries = Countries(tr?["countries"])
        };
    }

    private static List<StoreIspTerm> Terms(JsonNode? arr)
    {
        var terms = new List<StoreIspTerm>();
        if (arr is not JsonArray ta) return terms;
        foreach (var t in ta)
        {
            var codes = new List<string>();
            if (t?["countries"] is JsonArray ca)
                foreach (var c in ca) codes.Add(Str(c));
            terms.Add(new StoreIspTerm { Months = Int(t?["months"]), Days = Int(t?["days"]), PriceRub = Int(t?["price_rub"]),
                PriceRubMonth = Int(t?["price_rub_month"]), Countries = codes });
        }
        return terms.Where(t => t.Months > 0 && t.PriceRub > 0).ToList();
    }

    private static List<StoreGeo> Geo(JsonNode? arr)
    {
        var list = new List<StoreGeo>();
        if (arr is JsonArray a)
            foreach (var g in a) list.Add(new StoreGeo { Id = Int(g?["id"]), Name = Str(g?["name"]) });
        return list;
    }

    public async Task<List<StoreGeo>> GetStatesAsync(int countryId, CancellationToken ct = default)
    {
        var j = await PostAsync("/states", new JsonObject { ["country_id"] = countryId }, ct).ConfigureAwait(false);
        return Geo(j["states"]);
    }

    public async Task<List<StoreGeo>> GetCitiesAsync(int countryId, int stateId, CancellationToken ct = default)
    {
        var j = await PostAsync("/cities", new JsonObject { ["country_id"] = countryId, ["state_id"] = stateId }, ct)
            .ConfigureAwait(false);
        return Geo(j["cities"]);
    }

    public async Task<bool> IsAvailableAsync(string countryCode, string type, CancellationToken ct = default)
    {
        var j = await PostAsync("/availability", new JsonObject { ["country"] = countryCode, ["type"] = type }, ct)
            .ConfigureAwait(false);
        return Bool(j["available"]);
    }

    public async Task<int> QuoteAsync(string product, JsonObject parameters, CancellationToken ct = default)
    {
        var j = await PostAsync("/quote", new JsonObject { ["product"] = product, ["params"] = parameters }, ct)
            .ConfigureAwait(false);
        return Int(j["amount_rub"]);
    }

    /// <summary>Creates an order and returns (token, payment URL, amount).</summary>
    public async Task<(string token, string payUrl, int amount)> CreateOrderAsync(string product, JsonObject parameters,
        string method, CancellationToken ct = default)
    {
        var j = await PostAsync("/order", new JsonObject
        {
            ["product"] = product, ["params"] = parameters, ["method"] = method
        }, ct).ConfigureAwait(false);
        return (Str(j["token"]), Str(j["pay_url"]), Int(j["amount_rub"]));
    }

    public async Task<StoreOrderStatus> GetOrderAsync(string token, CancellationToken ct = default)
    {
        var j = await PostAsync("/order/status", new JsonObject { ["token"] = token }, ct).ConfigureAwait(false);
        return new StoreOrderStatus
        {
            Token = Str(j["token"]),
            State = Str(j["state"]),
            AmountRub = Int(j["amount_rub"]),
            Refunded = Bool(j["refunded"]),
            Proxy = j["proxy"] is JsonObject p ? Proxy(p) : null,
            Sms = j["sms"] is JsonObject n ? SmsNumber(n) : null
        };
    }

    // ---------------------------------------------------------------- numbers for SMS codes

    public async Task<List<SmsServiceInfo>> GetSmsCatalogAsync(CancellationToken ct = default)
    {
        var j = await PostAsync("/sms/catalog", new JsonObject(), ct).ConfigureAwait(false);
        var list = new List<SmsServiceInfo>();
        if (j["sms"]?["services"] is JsonArray a)
        {
            foreach (var n in a)
            {
                if (n is not JsonObject o) continue;
                var types = new List<SmsTypeInfo>();
                if (o["types"] is JsonArray ta)
                    foreach (var tn in ta)
                        if (tn is JsonObject t)
                            types.Add(new SmsTypeInfo
                            {
                                Id = Str(t["id"]), Title = Str(t["title"]), TitleEn = Str(t["title_en"]),
                                Available = Bool(t["available"]), PriceRub = Int(t["price_rub"])
                            });
                list.Add(new SmsServiceInfo { Id = Str(o["id"]), Title = Str(o["title"]), Maker = Str(o["maker"]), Types = types });
            }
        }
        return list;
    }

    public async Task<List<SmsNumberInfo>> GetSmsNumbersAsync(CancellationToken ct = default)
    {
        var j = await PostAsync("/sms/list", new JsonObject(), ct).ConfigureAwait(false);
        var list = new List<SmsNumberInfo>();
        if (j["numbers"] is JsonArray a)
            foreach (var n in a)
                if (n is JsonObject o) list.Add(SmsNumber(o));
        return list;
    }

    public async Task<SmsNumberInfo?> CancelSmsAsync(int id, CancellationToken ct = default)
    {
        var j = await PostAsync("/sms/cancel", new JsonObject { ["id"] = id }, ct).ConfigureAwait(false);
        return j["number"] is JsonObject o ? SmsNumber(o) : null;
    }

    private static SmsNumberInfo SmsNumber(JsonObject o)
    {
        var codes = new List<string>();
        if (o["codes"] is JsonArray a)
            foreach (var c in a)
                if (c is JsonValue v && v.TryGetValue<string>(out var s) && s.Length > 0) codes.Add(s);
        DateTime? exp = DateTime.TryParse(Str(o["expires_at"]), CultureInfo.InvariantCulture,
            DateTimeStyles.AdjustToUniversal | DateTimeStyles.AssumeUniversal, out var e) ? e : null;
        return new SmsNumberInfo
        {
            Id = Int(o["id"]), Service = Str(o["service"]), ServiceTitle = Str(o["service_title"]), Type = Str(o["type"]),
            Phone = Str(o["phone"]), Status = Str(o["status"]), Codes = codes, Message = Str(o["message"]),
            ExpiresAt = exp, CanCancel = Bool(o["can_cancel"]), Refunded = Bool(o["refunded"]), AmountRub = Int(o["amount_rub"])
        };
    }

    public async Task<List<StoreProxyInfo>> GetProxiesAsync(CancellationToken ct = default)
    {
        var j = await PostAsync("/proxies", new JsonObject(), ct).ConfigureAwait(false);
        var list = new List<StoreProxyInfo>();
        if (j["proxies"] is JsonArray a)
            foreach (var p in a)
                if (p is JsonObject o) list.Add(Proxy(o));
        return list;
    }

    public Task RefreshIpAsync(int proxyId, CancellationToken ct = default) =>
        PostAsync("/proxy/refresh-ip", new JsonObject { ["proxy_id"] = proxyId }, ct);

    private static StoreProxyInfo Proxy(JsonObject o)
    {
        DateTime? expires = null;
        if (DateTime.TryParse(Str(o["expires_at"]), System.Globalization.CultureInfo.InvariantCulture,
                System.Globalization.DateTimeStyles.AdjustToUniversal | System.Globalization.DateTimeStyles.AssumeUniversal,
                out var e))
            expires = e;
        return new StoreProxyInfo
        {
            Id = Int(o["id"]),
            Kind = Str(o["kind"]),
            Status = Str(o["status"]),
            Type = Str(o["type"]),
            Country = Country(o["country"]),
            State = Str(o["state"]) is { Length: > 0 } s ? s : null,
            City = Str(o["city"]) is { Length: > 0 } c ? c : null,
            Rotation = Str(o["rotation"]) is { Length: > 0 } r ? r : null,
            Ttl = IntN(o["ttl"]),
            GbTotal = IntN(o["gb_total"]),
            GbUsed = Dbl(o["gb_used"]),
            ExpiresAt = expires,
            RenewPending = Bool(o["renew_pending"]),
            CanRenew = Bool(o["can_renew"]),
            CanTopup = Bool(o["can_topup"]),
            CanRefreshIp = Bool(o["can_refresh_ip"]),
            Host = Str(o["host"]),
            Port = Int(o["port"]),
            Login = Str(o["login"]),
            Password = Str(o["password"])
        };
    }
}
