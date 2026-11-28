using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Text.Json;

namespace ProxyBridge.GUI.Services.Providers;

/// <summary>
/// Error from a provider API. Code: "bad_key", "network", "blocked" (anti-bot page instead of JSON),
/// "rate_limit", "balance" (not enough money) or "api" (the provider's own message is in Detail).
/// </summary>
public sealed class ProviderException : Exception
{
    public string Code { get; }
    public string Detail { get; }

    public ProviderException(string code, string detail = "") : base(detail.Length > 0 ? detail : code)
    {
        Code = code;
        Detail = detail;
    }
}

/// <summary>A country of a provider's directory, named in the interface language.</summary>
public sealed class ProviderCountry
{
    /// <summary>ISO code, upper case.</summary>
    public string Code { get; init; } = "";
    /// <summary>Numeric id in the provider directory (ASocks), 0 when the provider uses codes only.</summary>
    public int Id { get; init; }
    public string ApiName { get; init; } = "";
    public string Name => CountryNames.Name(Code, ApiName);
    public List<ProviderGeo> Cities { get; init; } = new();
}

/// <summary>A region or a city of a provider directory. Id 0 with an empty name means "any".</summary>
public sealed class ProviderGeo
{
    public int Id { get; init; }
    public string Name { get; init; } = "";
    public string Display => Name.Length > 0 ? Name : I18n.T("providers.any");
    public static ProviderGeo Any { get; } = new();
}

/// <summary>Account summary shown in the cabinet.</summary>
public sealed class ProviderAccount
{
    public decimal Balance { get; init; }
    /// <summary>Currency of Balance and of prices ("USD").</summary>
    public string Currency { get; init; } = "USD";
    /// <summary>Plan name from the provider, "" when it has none.</summary>
    public string Tariff { get; init; } = "";
    /// <summary>Extra lines under the balance: (i18n key of the label, value).</summary>
    public List<(string Label, string Value)> Lines { get; init; } = new();
}

/// <summary>A proxy in the provider cabinet, with everything needed to import it.</summary>
public sealed class ProviderProxy
{
    public string Id { get; init; } = "";
    public string Host { get; init; } = "";
    /// <summary>Port for HTTP. Equal to SocksPort when one port serves both protocols.</summary>
    public int HttpPort { get; init; }
    public int SocksPort { get; init; }
    public string Login { get; init; } = "";
    public string Password { get; init; } = "";
    public string CountryCode { get; init; } = "";
    public string City { get; init; } = "";
    /// <summary>Kind in the interface language: residential, mobile, IPv4, IPv6...</summary>
    public string Kind { get; init; } = "";
    public DateTime? ExpiresAt { get; init; }
    public bool Active { get; init; } = true;

    public bool HasHttp => HttpPort > 0;
    public bool HasSocks => SocksPort > 0;

    /// <summary>Line for the proxy list. Socks5 when the proxy has it and the user did not ask for HTTP.</summary>
    public string Raw(bool preferHttp)
    {
        var http = preferHttp ? HasHttp : !HasSocks;
        var port = http ? HttpPort : SocksPort;
        var scheme = http ? "http" : "socks5";
        var host = Host.Contains(':') && !Host.StartsWith('[') ? "[" + Host + "]" : Host;
        var auth = Login.Length > 0 ? Uri.EscapeDataString(Login) + ":" + Uri.EscapeDataString(Password) + "@" : "";
        return $"{scheme}://{auth}{host}:{port}";
    }

    /// <summary>Both lines this proxy can become, to tell whether it is already in the list.</summary>
    public IEnumerable<string> AllRaws()
    {
        if (HasSocks) yield return Raw(false);
        if (HasHttp) yield return Raw(true);
    }
}

/// <summary>Display names of the provider ids.</summary>
public static class ProviderNames
{
    public static string Display(string id) => id switch
    {
        AsocksClient.Id => AsocksClient.Name,
        ProxyLineClient.Id => ProxyLineClient.Name,
        _ => id,
    };
}

/// <summary>Country names in Russian and English from the bundled list (the same one the store uses).</summary>
public static class CountryNames
{
    private static readonly Dictionary<string, string[]> Map = Load();

    private static Dictionary<string, string[]> Load()
    {
        try
        {
            using var s = typeof(CountryNames).Assembly.GetManifestResourceStream("countries.json");
            if (s == null) return new();
            return JsonSerializer.Deserialize<Dictionary<string, string[]>>(s) ?? new();
        }
        catch (Exception ex)
        {
            AppLog.Warn("countries.json: " + ex.Message);
            return new();
        }
    }

    public static string Name(string code, string fallback = "")
    {
        code = (code ?? "").ToUpperInvariant();
        if (code == "UK") code = "GB";
        if (Map.TryGetValue(code, out var n) && n.Length >= 2)
            return I18n.Instance.Language == "en" ? n[1] : n[0];
        return fallback.Length > 0 ? fallback : code;
    }
}

internal static class Json
{
    public static string Str(JsonElement e, string name)
    {
        if (e.ValueKind != JsonValueKind.Object || !e.TryGetProperty(name, out var v)) return "";
        return v.ValueKind switch
        {
            JsonValueKind.String => v.GetString() ?? "",
            JsonValueKind.Number => v.GetRawText(),
            JsonValueKind.True => "true",
            JsonValueKind.False => "false",
            _ => ""
        };
    }

    /// <summary>Numbers that may come as JSON numbers or as quoted strings ("12.41").</summary>
    public static decimal Dec(JsonElement e, string name) =>
        decimal.TryParse(Str(e, name), NumberStyles.Float, CultureInfo.InvariantCulture, out var d) ? d : 0m;

    public static int Int(JsonElement e, string name) =>
        int.TryParse(Str(e, name), NumberStyles.Integer, CultureInfo.InvariantCulture, out var i) ? i
        : decimal.TryParse(Str(e, name), NumberStyles.Float, CultureInfo.InvariantCulture, out var d) ? (int)d : 0;

    public static JsonElement Prop(JsonElement e, string name) =>
        e.ValueKind == JsonValueKind.Object && e.TryGetProperty(name, out var v) ? v : default;

    public static IEnumerable<JsonElement> Items(JsonElement e) =>
        e.ValueKind == JsonValueKind.Array ? e.EnumerateArray() : Enumerable.Empty<JsonElement>();
}
