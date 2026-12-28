using System;
using System.Globalization;
using System.Net;
using System.Net.Http;
using System.Net.Http.Headers;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Threading;
using System.Threading.Tasks;

namespace ProxyBridge.GUI.Services;

/// <summary>Error from the site API: Code is the server error code, "network" or "server".</summary>
public sealed class SiteLinkException : Exception
{
    public string Code { get; }
    public SiteLinkException(string code) : base(code) { Code = code; }
}

/// <summary>Current prices of the virtual cards (GET /api/cards/prices), for the price line of the page.</summary>
public sealed class CardPrices
{
    public double IssueUsd { get; init; }
    public int IssueRub { get; init; }
    public double UsdRub { get; init; }
    public double LoadFeePct { get; init; }
    public bool IsLoaded => UsdRub > 0 && IssueRub > 0;
}

/// <summary>
/// The cards cabinet and the chat with neural networks live on the site; the program opens them in the browser
/// already signed in. Server side: POST /api/ai/key-link gives a one-time sign-in link for the licence key of the
/// program. The link is valid 15 minutes and is used at once: it is never stored, logged or shown.
/// </summary>
public sealed class SiteLinkService
{
    public static SiteLinkService Instance { get; } = new();

    /// <summary>An earlier build kept a site session in config.json under this name; nothing uses it any more.</summary>
    private const string OldTokenSlot = "pb_account";
    private static readonly HttpClient Http = CreateHttpClient();
    private readonly string _base;
    private readonly string _preview;
    private readonly string _aiPreview;

    private SiteLinkService()
    {
        var lic = LicenseService.Instance.ApiBase;
        _base = lic.EndsWith("/license", StringComparison.OrdinalIgnoreCase)
            ? lic[..^"/license".Length]
            : lic.TrimEnd('/') + "/..";
        // while a section is in closed preview on the server, a tester passes the preview word this way
        _preview = (Environment.GetEnvironmentVariable("PROXYBRIDGE_CARDS_PREVIEW") ?? "").Trim();
        _aiPreview = (Environment.GetEnvironmentVariable("PROXYBRIDGE_AI_PREVIEW") ?? "").Trim();
    }

    private static HttpClient CreateHttpClient()
    {
        var client = new HttpClient { Timeout = TimeSpan.FromSeconds(20) };
        client.DefaultRequestHeaders.Accept.Add(new MediaTypeWithQualityHeaderValue("application/json"));
        client.DefaultRequestHeaders.UserAgent.ParseAdd("ProxyBridge/" + LicenseService.AppVersion);
        return client;
    }

    /// <summary>The page without a sign-in: the cabinet ("cabinet") or the chat ("chat") on the site.</summary>
    public string PlainUrl(string place)
    {
        var site = _base.EndsWith("/api", StringComparison.OrdinalIgnoreCase) ? _base[..^"/api".Length] : _base;
        return site.TrimEnd('/') + (place == "chat" ? "/chat/" : "/cabinet/");
    }

    /// <summary>Removes the site session an earlier build may have left in config.json. Call once at start.</summary>
    public static void ForgetOldSession()
    {
        try
        {
            var config = ConfigManager.LoadConfig();
            if (!config.ProviderKeys.Remove(OldTokenSlot)) return;
            ConfigManager.SaveConfig(config);
        }
        catch (Exception ex)
        {
            AppLog.Warn("site link: cannot clear the old session: " + ex.GetType().Name);
        }
    }

    private async Task<JsonObject> SendAsync(HttpMethod method, string path, JsonObject? body, CancellationToken ct)
    {
        using var request = new HttpRequestMessage(method, _base + path);
        if (body != null) request.Content = new StringContent(body.ToJsonString(), Encoding.UTF8, "application/json");
        if (_preview.Length > 0) request.Headers.TryAddWithoutValidation("X-Cards-Preview", _preview);
        if (_aiPreview.Length > 0) request.Headers.TryAddWithoutValidation("X-Ai-Preview", _aiPreview);
        HttpResponseMessage response;
        try
        {
            response = await Http.SendAsync(request, ct).ConfigureAwait(false);
        }
        catch (OperationCanceledException) when (ct.IsCancellationRequested)
        {
            throw;
        }
        catch (Exception ex)
        {
            AppLog.Warn($"site {path}: {ex.GetType().Name}");
            throw new SiteLinkException("network");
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
            catch (Exception ex) when (ex is HttpRequestException or System.IO.IOException)
            {
                AppLog.Warn($"site {path}: {ex.GetType().Name}");
                throw new SiteLinkException("network");
            }
            if (!response.IsSuccessStatusCode || json == null || !Bool(json["ok"]))
            {
                var code = Str(json?["error"]);
                if (code.Length == 0) code = response.StatusCode == HttpStatusCode.NotFound ? "not_found" : "server";
                // the status and the code only: the body of a good answer carries the sign-in link
                AppLog.Warn($"site {path}: {(int)response.StatusCode} {code}");
                throw new SiteLinkException(code);
            }
            return json;
        }
    }

    /// <summary>
    /// A one-time link that opens the cabinet ("cabinet") or the chat ("chat") signed in to the account of the key.
    /// When the key has no email the server answers with the plain page (signedIn false). Open it at once.
    /// Errors: not_found, revoked, expired, not_activated, too_often, blocked, network, server.
    /// </summary>
    public async Task<(string url, bool signedIn)> GetKeyLinkAsync(string key, string hwid, string place, CancellationToken ct = default)
    {
        var j = await SendAsync(HttpMethod.Post, "/ai/key-link",
            new JsonObject { ["key"] = key, ["hwid"] = hwid, ["place"] = place }, ct).ConfigureAwait(false);
        var url = Str(j["url"]);
        // only a web address goes to the system browser
        if (!Uri.TryCreate(url, UriKind.Absolute, out var uri) || (uri.Scheme != Uri.UriSchemeHttps && uri.Scheme != Uri.UriSchemeHttp))
            throw new SiteLinkException("server");
        return (url, Bool(j["signed_in"]));
    }

    public async Task<CardPrices> GetCardPricesAsync(CancellationToken ct = default)
    {
        var j = await SendAsync(HttpMethod.Get, "/cards/prices", null, ct).ConfigureAwait(false);
        return new CardPrices
        {
            IssueUsd = Dbl(j["issue_usd"]), IssueRub = (int)Dbl(j["issue_rub"]), UsdRub = Dbl(j["usd_rub"]),
            LoadFeePct = Dbl(j["load_fee_pct"])
        };
    }

    private static string Str(JsonNode? n) => n is JsonValue v && v.TryGetValue<string>(out var s) ? s : "";
    private static bool Bool(JsonNode? n) => n is JsonValue v && v.TryGetValue<bool>(out var b) && b;

    private static double Dbl(JsonNode? n)
    {
        if (n is not JsonValue v) return 0;
        if (v.TryGetValue<double>(out var d)) return d;
        return v.TryGetValue<string>(out var s) && double.TryParse(s, NumberStyles.Float, CultureInfo.InvariantCulture, out d) ? d : 0;
    }
}
