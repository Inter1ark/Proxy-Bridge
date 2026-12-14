using System;
using System.Globalization;
using System.Net.Http;
using System.Net.Http.Headers;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.Json.Serialization;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using Microsoft.Win32;

namespace ProxyBridge.GUI.Services;

/// <summary>Locally cached license information (mirrors the license fields of AppConfig).</summary>
public class LicenseState
{
    public string Key { get; set; } = "";
    public string Plan { get; set; } = "";
    public DateTime? ExpiresAt { get; set; }
    public DateTime? LastCheckUtc { get; set; }
    public string Hwid { get; set; } = "";
    /// <summary>The key's device limit and current use from the last server check; 0 when not known yet.</summary>
    public int MaxDevices { get; set; }
    public int ActivatedDevices { get; set; }

    public bool HasKey => !string.IsNullOrWhiteSpace(Key);

    public TimeSpan CacheAge => LastCheckUtc.HasValue
        ? DateTime.UtcNow - LastCheckUtc.Value
        : TimeSpan.MaxValue;

    public bool IsExpiredLocally => ExpiresAt.HasValue && ExpiresAt.Value <= DateTime.UtcNow;

    public string PlanDisplayName => LicenseService.PlanToDisplayName(Plan);

    public string ExpiresDisplay => ExpiresAt.HasValue
        ? ExpiresAt.Value.ToLocalTime().ToString("dd.MM.yyyy", CultureInfo.InvariantCulture)
        : I18n.T("license.never_expires");

    public string MaskedKey => LicenseService.MaskKey(Key);
}

/// <summary>Result of an activate / verify call.</summary>
public class LicenseResult
{
    public bool Ok { get; set; }
    /// <summary>Server error code (not_found, expired, device_limit, revoked, not_activated, bad_request) or "network".</summary>
    public string Error { get; set; } = "";
    public string Message { get; set; } = "";
    public string Plan { get; set; } = "";
    public DateTime? ExpiresAt { get; set; }
    public int ActivatedDevices { get; set; }
    public int MaxDevices { get; set; }

    public bool IsNetworkError => !Ok && Error == "network";
}

/// <summary>What the app should do at startup.</summary>
public enum LicenseStartupDecision
{
    /// <summary>No key or cache unusable: show the activation window.</summary>
    NotLicensed,
    /// <summary>Cache is fresh: open the main window and verify in the background.</summary>
    LicensedCached,
    /// <summary>Key present but cache is stale or locally expired: must verify online before opening the main window.</summary>
    NeedsOnlineVerify
}

// ---- API DTOs (source generated, see LicenseJsonContext) ----

public class LicenseActivateRequest
{
    [JsonPropertyName("key")] public string Key { get; set; } = "";
    [JsonPropertyName("hwid")] public string Hwid { get; set; } = "";
    [JsonPropertyName("app_version")] public string AppVersion { get; set; } = "";
    [JsonPropertyName("platform")] public string Platform { get; set; } = DeviceInfo.Platform;
    [JsonPropertyName("os")] public string Os { get; set; } = DeviceInfo.Os;
    [JsonPropertyName("model")] public string Model { get; set; } = DeviceInfo.Model;
}

/// <summary>What the license server records about the device: platform, OS version, CPU architecture.</summary>
public static class DeviceInfo
{
    public static string Platform => OperatingSystem.IsMacOS() ? "macos" : "windows";

    public static string Os
    {
        get
        {
            try
            {
                var v = Environment.OSVersion.Version;
                if (OperatingSystem.IsMacOS()) return $"macOS {v.Major}.{v.Minor}";
                // Windows 11 still reports 10.0; the build number tells them apart.
                return v.Build >= 22000 ? $"Windows 11 ({v.Build})" : $"Windows {v.Major} ({v.Build})";
            }
            catch
            {
                return "";
            }
        }
    }

    public static string Model => System.Runtime.InteropServices.RuntimeInformation.OSArchitecture switch
    {
        System.Runtime.InteropServices.Architecture.Arm64 => OperatingSystem.IsMacOS() ? "Apple Silicon" : "ARM64",
        System.Runtime.InteropServices.Architecture.X64 => OperatingSystem.IsMacOS() ? "Intel" : "x64",
        var a => a.ToString(),
    };
}

/// <summary>POST /api/license/trial: a free trial day for this device, the key is mailed to the email.</summary>
public class LicenseTrialRequest
{
    [JsonPropertyName("email")] public string Email { get; set; } = "";
    [JsonPropertyName("hwid")] public string Hwid { get; set; } = "";
    [JsonPropertyName("app_version")] public string AppVersion { get; set; } = "";
    [JsonPropertyName("platform")] public string Platform { get; set; } = DeviceInfo.Platform;
    [JsonPropertyName("os")] public string Os { get; set; } = DeviceInfo.Os;
    [JsonPropertyName("model")] public string Model { get; set; } = DeviceInfo.Model;
}

public class LicenseDeactivateRequest
{
    [JsonPropertyName("key")] public string Key { get; set; } = "";
    [JsonPropertyName("hwid")] public string Hwid { get; set; } = "";
}

public class LicenseApiResponse
{
    [JsonPropertyName("ok")] public bool Ok { get; set; }
    [JsonPropertyName("error")] public string? Error { get; set; }
    [JsonPropertyName("plan")] public string? Plan { get; set; }
    [JsonPropertyName("expires_at")] public string? ExpiresAt { get; set; }
    [JsonPropertyName("activated_devices")] public int? ActivatedDevices { get; set; }
    [JsonPropertyName("max_devices")] public int? MaxDevices { get; set; }
    [JsonPropertyName("key")] public string? Key { get; set; }
}

[JsonSourceGenerationOptions(DefaultIgnoreCondition = JsonIgnoreCondition.WhenWritingNull)]
[JsonSerializable(typeof(LicenseActivateRequest))]
[JsonSerializable(typeof(LicenseDeactivateRequest))]
[JsonSerializable(typeof(LicenseTrialRequest))]
[JsonSerializable(typeof(LicenseApiResponse))]
internal partial class LicenseJsonContext : JsonSerializerContext
{
}

/// <summary>
/// Client side of the ProxyBridge license API (docs/LICENSE_API.md).
/// Persists the license cache in AppConfig via ConfigManager.
/// </summary>
public class LicenseService
{
    public const string DefaultApiBase = "https://www.proxybridge.org/api/license";
    public const string BuyUrl = "https://www.proxybridge.org/buy.html";

    /// <summary>The site page that extends this same key (the paid days are added to it).</summary>
    public static string RenewUrl(string key, string? plan = null)
    {
        var p = plan == "3months" ? "3months" : "month";
        return $"{BuyUrl}?renew={Uri.EscapeDataString(NormalizeKey(key))}&plan={p}"
               + (I18n.Instance.IsRussian ? "" : "&lang=en");
    }

    /// <summary>The site page that adds device slots to this same key.</summary>
    public static string AddDevicesUrl(string key) =>
        $"{BuyUrl}?add={Uri.EscapeDataString(NormalizeKey(key))}" + (I18n.Instance.IsRussian ? "" : "&lang=en");

    /// <summary>Days before the end when the app starts offering to renew.</summary>
    public static readonly TimeSpan RenewWarning = TimeSpan.FromDays(3);
    public static readonly TimeSpan CacheLifetime = TimeSpan.FromDays(7);

    private static readonly Lazy<LicenseService> _instance = new(() => new LicenseService());
    public static LicenseService Instance => _instance.Value;

    private static readonly HttpClient Http = CreateHttpClient();

    private readonly object _lock = new();
    private string? _hwid;

    public string ApiBase { get; }

    public LicenseService()
    {
        var env = Environment.GetEnvironmentVariable("PROXYBRIDGE_API_BASE");
        ApiBase = string.IsNullOrWhiteSpace(env) ? DefaultApiBase : env.Trim().TrimEnd('/');
    }

    private static HttpClient CreateHttpClient()
    {
        var client = new HttpClient { Timeout = TimeSpan.FromSeconds(10) };
        client.DefaultRequestHeaders.Accept.Add(new MediaTypeWithQualityHeaderValue("application/json"));
        client.DefaultRequestHeaders.UserAgent.ParseAdd("ProxyBridge/" + AppVersion);
        return client;
    }

    public static string AppVersion
    {
        get
        {
            var v = Assembly.GetExecutingAssembly().GetName().Version;
            return v != null ? $"{v.Major}.{v.Minor}.{v.Build}" : "3.2.0";
        }
    }

    // ------------------------------------------------------------------
    // Cached state
    // ------------------------------------------------------------------

    public LicenseState GetCachedState()
    {
        var config = ConfigManager.LoadConfig();
        return new LicenseState
        {
            Key = config.LicenseKey ?? "",
            Plan = config.LicensePlan ?? "",
            ExpiresAt = ParseIso(config.LicenseExpiresAt),
            LastCheckUtc = ParseIso(config.LicenseLastCheckUtc),
            Hwid = config.LicenseHwid ?? "",
            MaxDevices = config.LicenseMaxDevices,
            ActivatedDevices = config.LicenseActivatedDevices
        };
    }

    /// <summary>
    /// Startup rule:
    /// key empty -> NotLicensed;
    /// cache within 7 days and not locally expired -> LicensedCached (verify in background);
    /// otherwise -> NeedsOnlineVerify.
    /// </summary>
    public LicenseStartupDecision GetStartupDecision()
    {
        var state = GetCachedState();
        if (!state.HasKey) return LicenseStartupDecision.NotLicensed;
        if (state.CacheAge <= CacheLifetime && !state.IsExpiredLocally)
            return LicenseStartupDecision.LicensedCached;
        return LicenseStartupDecision.NeedsOnlineVerify;
    }

    /// <summary>The key that ended (see VerifyAsync), or "" when there is none.</summary>
    public string GetExpiredKey() => ConfigManager.LoadConfig().LicenseExpiredKey ?? "";

    /// <summary>Removes the license from the local cache (the HWID is kept).
    /// With expired the key is remembered, so the activation window can offer to renew it.</summary>
    public void ClearLicense(bool expired = false)
    {
        lock (_lock)
        {
            var config = ConfigManager.LoadConfig();
            config.LicenseExpiredKey = expired ? config.LicenseKey ?? "" : "";
            config.LicenseKey = "";
            config.LicensePlan = "";
            config.LicenseExpiresAt = "";
            config.LicenseLastCheckUtc = "";
            ConfigManager.SaveConfig(config);
        }
    }

    private void SaveLicense(string key, LicenseResult result)
    {
        lock (_lock)
        {
            var config = ConfigManager.LoadConfig();
            config.LicenseKey = key;
            config.LicensePlan = result.Plan ?? "";
            config.LicenseExpiresAt = result.ExpiresAt.HasValue
                ? result.ExpiresAt.Value.ToUniversalTime().ToString("yyyy-MM-dd'T'HH:mm:ss'Z'", CultureInfo.InvariantCulture)
                : "";
            config.LicenseLastCheckUtc = DateTime.UtcNow.ToString("yyyy-MM-dd'T'HH:mm:ss'Z'", CultureInfo.InvariantCulture);
            config.LicenseHwid = GetHwid();
            config.LicenseExpiredKey = "";
            if (result.MaxDevices > 0)
            {
                config.LicenseMaxDevices = result.MaxDevices;
                config.LicenseActivatedDevices = result.ActivatedDevices;
            }
            ConfigManager.SaveConfig(config);
        }
    }

    // ------------------------------------------------------------------
    // API calls
    // ------------------------------------------------------------------

    public async Task<LicenseResult> ActivateAsync(string key)
    {
        var normalized = NormalizeKey(key);
        if (!IsValidKeyFormat(normalized))
            return Fail("bad_request");

        var result = await PostLicenseAsync("activate", normalized);
        if (result.Ok)
            SaveLicense(normalized, result);
        return result;
    }

    /// <summary>
    /// Free trial day: the server issues a key for the email, binds it to this device and mails it.
    /// On success the key is saved like after an activation; Key holds it for the caller.
    /// </summary>
    public async Task<(LicenseResult Result, string Key)> StartTrialAsync(string email)
    {
        try
        {
            var body = JsonSerializer.Serialize(
                new LicenseTrialRequest { Email = (email ?? "").Trim(), Hwid = GetHwid(), AppVersion = AppVersion },
                LicenseJsonContext.Default.LicenseTrialRequest);
            using var content = new StringContent(body, Encoding.UTF8, "application/json");
            using var response = await Http.PostAsync(ApiBase + "/trial", content);
            var text = await response.Content.ReadAsStringAsync();
            LicenseApiResponse? api = null;
            try { api = JsonSerializer.Deserialize(text, LicenseJsonContext.Default.LicenseApiResponse); }
            catch { /* non-JSON body: a network problem */ }
            if (api == null) return (Fail("network"), "");
            var key = NormalizeKey(api.Key ?? "");
            if (!api.Ok || !IsValidKeyFormat(key))
                return (Fail(string.IsNullOrWhiteSpace(api.Error) ? "server" : api.Error!), "");
            var result = new LicenseResult
            {
                Ok = true,
                Plan = api.Plan ?? "trial",
                ExpiresAt = ParseIso(api.ExpiresAt),
                ActivatedDevices = api.ActivatedDevices ?? 1,
                MaxDevices = api.MaxDevices ?? 0
            };
            SaveLicense(key, result);
            return (result, key);
        }
        catch (Exception)
        {
            return (Fail("network"), "");
        }
    }

    /// <summary>
    /// Verifies the cached key online. On ok:false (any server error) the local cache is cleared.
    /// On a network error the cache is left untouched; the caller decides by cache age.
    /// </summary>
    public async Task<LicenseResult> VerifyAsync()
    {
        var state = GetCachedState();
        if (!state.HasKey)
            return Fail("not_found");

        var result = await PostLicenseAsync("verify", state.Key);
        if (result.Ok)
            SaveLicense(state.Key, result);
        else if (!result.IsNetworkError)
            ClearLicense(expired: result.Error == "expired");
        return result;
    }

    /// <summary>
    /// Re-reads the end date while the app runs (picks up a renewal made on the site).
    /// Saves on success and never clears the cache: the app keeps running until its next start.
    /// </summary>
    public async Task<LicenseResult> RefreshQuietAsync()
    {
        var state = GetCachedState();
        if (!state.HasKey)
            return Fail("not_found");
        var result = await PostLicenseAsync("verify", state.Key);
        if (result.Ok)
            SaveLicense(state.Key, result);
        return result;
    }

    /// <summary>
    /// Full startup check for the "stale cache" path: verifies online, and on a network error
    /// allows the app only if the cache is younger than 7 days and not locally expired.
    /// </summary>
    public async Task<LicenseResult> VerifyForStartupAsync()
    {
        var state = GetCachedState();
        var result = await VerifyAsync();
        if (result.IsNetworkError && state.HasKey && state.CacheAge < CacheLifetime && !state.IsExpiredLocally)
        {
            return new LicenseResult
            {
                Ok = true,
                Plan = state.Plan,
                ExpiresAt = state.ExpiresAt
            };
        }
        return result;
    }

    public async Task DeactivateAsync()
    {
        var state = GetCachedState();
        if (!state.HasKey) return;

        try
        {
            var body = JsonSerializer.Serialize(
                new LicenseDeactivateRequest { Key = state.Key, Hwid = GetHwid() },
                LicenseJsonContext.Default.LicenseDeactivateRequest);
            using var content = new StringContent(body, Encoding.UTF8, "application/json");
            using var response = await Http.PostAsync(ApiBase + "/deactivate", content);
            // The response is informational only; the local license is cleared by the caller regardless.
            _ = response.StatusCode;
        }
        catch
        {
            // Network failure: the server slot stays busy, but the local device is unlinked anyway.
        }
    }

    /// <summary>
    /// Proxy list sync with the other devices of this key (POST /api/license/proxies): sends the whole local
    /// list plus the local deletions, returns the merged list from the server, or null when there is no key,
    /// no network or the server refused.
    /// </summary>
    public async Task<JsonObject?> SyncProxiesAsync(JsonArray items)
    {
        var state = GetCachedState();
        if (!state.HasKey) return null;
        try
        {
            var body = new JsonObject
            {
                ["key"] = state.Key,
                ["hwid"] = GetHwid(),
                ["app_version"] = AppVersion,
                ["platform"] = DeviceInfo.Platform,
                ["os"] = DeviceInfo.Os,
                ["model"] = DeviceInfo.Model,
                ["items"] = items
            };
            using var content = new StringContent(body.ToJsonString(), Encoding.UTF8, "application/json");
            using var response = await Http.PostAsync(ApiBase + "/proxies", content);
            var text = await response.Content.ReadAsStringAsync();
            var json = JsonNode.Parse(text) as JsonObject;
            if (json == null || json["ok"]?.GetValue<bool>() != true)
            {
                AppLog.Warn($"proxy sync: {(int)response.StatusCode} {json?["error"]?.GetValue<string>() ?? "bad response"}");
                return null;
            }
            return json;
        }
        catch (Exception ex)
        {
            AppLog.Warn("proxy sync: " + ex.GetType().Name);
            return null;
        }
    }

    private async Task<LicenseResult> PostLicenseAsync(string endpoint, string key)
    {
        try
        {
            var body = JsonSerializer.Serialize(
                new LicenseActivateRequest { Key = key, Hwid = GetHwid(), AppVersion = AppVersion },
                LicenseJsonContext.Default.LicenseActivateRequest);
            using var content = new StringContent(body, Encoding.UTF8, "application/json");
            using var response = await Http.PostAsync(ApiBase + "/" + endpoint, content);
            var text = await response.Content.ReadAsStringAsync();

            LicenseApiResponse? api = null;
            try
            {
                api = JsonSerializer.Deserialize(text, LicenseJsonContext.Default.LicenseApiResponse);
            }
            catch
            {
                // non-JSON body (proxy page, 5xx html): treated as a network problem below
            }

            if (api == null)
                return Fail("network");

            if (api.Ok)
            {
                return new LicenseResult
                {
                    Ok = true,
                    Plan = api.Plan ?? "",
                    ExpiresAt = ParseIso(api.ExpiresAt),
                    ActivatedDevices = api.ActivatedDevices ?? 0,
                    MaxDevices = api.MaxDevices ?? 0
                };
            }

            var code = string.IsNullOrWhiteSpace(api.Error) ? "bad_request" : api.Error!;
            return Fail(code);
        }
        catch (Exception)
        {
            // HttpRequestException, TaskCanceledException (timeout), socket errors
            return Fail("network");
        }
    }

    private static LicenseResult Fail(string code) => new()
    {
        Ok = false,
        Error = code,
        Message = ErrorToMessage(code)
    };

    // ------------------------------------------------------------------
    // HWID
    // ------------------------------------------------------------------

    /// <summary>
    /// SHA-256 hex (lowercase) of MachineGuid + MachineName. Falls back to a random GUID
    /// persisted in the config when the registry cannot be read.
    /// </summary>
    public string GetHwid()
    {
        if (_hwid != null) return _hwid;

        lock (_lock)
        {
            if (_hwid != null) return _hwid;

            string? machineGuid = ReadMachineGuid();
            if (!string.IsNullOrWhiteSpace(machineGuid))
            {
                _hwid = Sha256Hex(machineGuid + "|" + Environment.MachineName);
                return _hwid;
            }

            // No MachineGuid (macOS): the id saved in the config keeps the existing activations
            var config = ConfigManager.LoadConfig();
            if (!string.IsNullOrWhiteSpace(config.LicenseHwid) && config.LicenseHwid.Length == 64)
            {
                _hwid = config.LicenseHwid;
                return _hwid;
            }

            // A Mac without a saved id: its hardware UUID, so a reset config or a second start in another
            // context does not make the same Mac a new device (clients ran out of device slots, 12.12).
            // A random id stays the last resort.
            var platformUuid = OperatingSystem.IsMacOS() ? ReadMacPlatformUuid() : null;
            _hwid = !string.IsNullOrWhiteSpace(platformUuid)
                ? Sha256Hex("mac|" + platformUuid.Trim().ToUpperInvariant())
                : Sha256Hex(Guid.NewGuid().ToString("N") + "|" + Environment.MachineName);
            config.LicenseHwid = _hwid;
            ConfigManager.SaveConfig(config);
            return _hwid;
        }
    }

    /// <summary>IOPlatformUUID of the Mac (ioreg), the same for every user and every reinstall; null when unknown.</summary>
    private static string? ReadMacPlatformUuid()
    {
        try
        {
            using var p = System.Diagnostics.Process.Start(new System.Diagnostics.ProcessStartInfo
            {
                FileName = "/usr/sbin/ioreg",
                Arguments = "-rd1 -c IOPlatformExpertDevice",
                RedirectStandardOutput = true,
                UseShellExecute = false,
                CreateNoWindow = true
            });
            if (p == null) return null;
            var text = p.StandardOutput.ReadToEnd();
            p.WaitForExit(3000);
            var m = Regex.Match(text, "\"IOPlatformUUID\"\\s*=\\s*\"([0-9A-Fa-f-]{36})\"");
            return m.Success ? m.Groups[1].Value : null;
        }
        catch
        {
            return null;
        }
    }

    private static string? ReadMachineGuid()
    {
        try
        {
            using var baseKey = RegistryKey.OpenBaseKey(RegistryHive.LocalMachine, RegistryView.Registry64);
            using var key = baseKey.OpenSubKey(@"SOFTWARE\Microsoft\Cryptography", false);
            return key?.GetValue("MachineGuid") as string;
        }
        catch
        {
            return null;
        }
    }

    private static string Sha256Hex(string input)
    {
        var bytes = SHA256.HashData(Encoding.UTF8.GetBytes(input));
        return Convert.ToHexString(bytes).ToLowerInvariant();
    }

    // ------------------------------------------------------------------
    // Helpers
    // ------------------------------------------------------------------

    private static readonly Regex KeyRegex = new("^PB-[A-Z0-9]{4}-[A-Z0-9]{4}-[A-Z0-9]{4}-[A-Z0-9]{4}$", RegexOptions.Compiled);

    /// <summary>Uppercases and re-inserts dashes: accepts "pb-xxxx-...", "PBXXXX...", or just the 16 chars.</summary>
    public static string NormalizeKey(string? raw)
    {
        if (string.IsNullOrWhiteSpace(raw)) return "";
        var sb = new StringBuilder();
        foreach (var ch in raw.ToUpperInvariant())
        {
            if (char.IsLetterOrDigit(ch) && ch < 128) sb.Append(ch);
        }
        var compact = sb.ToString();
        if (compact.Length == 16) compact = "PB" + compact;
        if (compact.Length == 18 && compact.StartsWith("PB", StringComparison.Ordinal))
        {
            var body = compact.Substring(2);
            return $"PB-{body.Substring(0, 4)}-{body.Substring(4, 4)}-{body.Substring(8, 4)}-{body.Substring(12, 4)}";
        }
        return raw.Trim().ToUpperInvariant();
    }

    public static bool IsValidKeyFormat(string key) => KeyRegex.IsMatch(key);

    public static string MaskKey(string? key)
    {
        var k = NormalizeKey(key);
        if (!IsValidKeyFormat(k)) return "";
        return "PB-****-****-****-" + k.Substring(k.Length - 4);
    }

    public static string PlanToDisplayName(string? plan) => plan switch
    {
        "month" => I18n.T("plan.month"),
        "3months" => I18n.T("plan.3months"),
        "lifetime" => I18n.T("plan.lifetime"),
        "trial" => I18n.T("plan.trial"),
        _ => string.IsNullOrWhiteSpace(plan) ? "" : plan
    };

    /// <summary>i18n key for a license error code (see docs/LICENSE_API.md).</summary>
    public static string ErrorToKey(string? code) => code switch
    {
        "not_found" or "expired" or "device_limit" or "revoked" or "not_activated" or "bad_request" or "network"
            or "bad_email" or "trial_used" or "trial_used_email" or "too_many_trials" or "trial_disabled"
            => "license.err." + code,
        _ => "license.err.server"
    };

    /// <summary>Localized message for a license error code, in the current language.</summary>
    public static string ErrorToMessage(string? code) => I18n.T(ErrorToKey(code), code ?? "");

    private static DateTime? ParseIso(string? value)
    {
        if (string.IsNullOrWhiteSpace(value)) return null;
        if (DateTimeOffset.TryParse(value, CultureInfo.InvariantCulture, DateTimeStyles.AssumeUniversal | DateTimeStyles.AdjustToUniversal, out var dto))
            return dto.UtcDateTime;
        return null;
    }
}
