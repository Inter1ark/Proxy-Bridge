using System;
using System.Linq;
using System.Threading.Tasks;
using ProxyBridge.GUI.Services;

namespace ProxyBridge.GUI.ViewModels;

/// <summary>
/// One-click change of the proxy protocol (SOCKS5 or HTTP) and "copy proxy" (owner, 25.12). The protocol is a
/// part of the saved proxy string, so a switch replaces the string everywhere it is used: rules, "all other
/// apps", name, provider mark. Other devices of the key get the change through the proxy sync.
/// </summary>
public partial class MainWindowViewModel
{
    /// <summary>The proxy is in the list, maybe with another protocol than the store or the provider gave.</summary>
    private bool HasEndpoint(string raw) =>
        FindProxy(raw) != null
        || (ProxyParser.TryParse(raw, out var p) && Proxies.Any(x => x.Parsed.SameEndpoint(p) && x.Parsed.Pass == p.Pass));

    private void SwitchProtocol(ProxyItem? item, bool http)
    {
        if (item == null || item.IsHttp == http || Proxies.IndexOf(item) < 0) return;
        var raw = item.Parsed.ToUrl(http);
        if (!ProxyParser.TryParse(raw, out var parsed)) return;
        if (Proxies.Any(p => p.IsHttp == http && p.Parsed.SameEndpoint(parsed)))
        {
            ProxiesStatus.Set("proxies.protocol_exists", StatusKind.Warning, parsed.Type);
            return;
        }
        var (fresh, used) = ReplaceProxyCore(item, raw, parsed);
        SaveSettings();
        Providers.RefreshInList();
        Store.SyncInList();
        Log($"Protocol of {parsed.HostPort} changed to {parsed.Type}");
        ProxiesStatus.Set("proxies.protocol_changed", StatusKind.Success, parsed.Type);
        if (used) OnRulesChanged();
        _ = CheckProxyByUser(fresh);
    }

    /// <summary>
    /// Puts another spelling of a proxy in place of <paramref name="item"/>: same position and name, and every
    /// rule follows it (no save). Used is true when a rule or "all other apps" goes through it.
    /// </summary>
    private (ProxyItem Fresh, bool Used) ReplaceProxyCore(ProxyItem item, string raw, ParsedProxy parsed)
    {
        var index = Proxies.IndexOf(item);
        var used = false;
        var wasLoading = _loading;
        _loading = true;
        try
        {
            if (_proxyLabels.Remove(item.Raw, out var label)) _proxyLabels[raw] = label;
            if (_proxySources.Remove(item.Raw, out var source)) _proxySources[raw] = source;
            _proxyChecks.Remove(item.Raw);

            var fresh = CreateItem(raw, parsed);
            var choice = new ProxyChoice(fresh);
            Proxies[index] = fresh;
            // the new choice goes in first and the old one leaves last, so no picker is ever left empty
            var old = ProxyChoices.FirstOrDefault(c => ReferenceEquals(c.Item, item));
            ProxyChoices.Insert(index + 1, choice);
            foreach (var row in Rules)
            {
                if (row.Mapping.ProxyString != item.Raw) continue;
                row.SetChoiceSilently(choice);
                used = true;
            }
            if (_defaultChoice.Raw == item.Raw)
            {
                SetDefaultChoice(choice, apply: false);
                used = true;
            }
            if (old != null) ProxyChoices.Remove(old);
            return (fresh, used);
        }
        finally
        {
            _loading = wasLoading;
        }
    }

    /// <summary>A check the person asked for: when it fails, the panel on the right says why and what to do.</summary>
    private async Task CheckProxyByUser(ProxyItem? item)
    {
        if (item == null || item.IsChecking) return;
        await CheckProxy(item);
        if (item.Check is { Ok: false } bad && Proxies.Contains(item))
            ProxiesStatus.Set("proxies.check_failed", StatusKind.Error, item.Name, I18n.T(ProxyItem.ErrorHelpKey(bad.Error)));
        else if (ProxiesStatus.Key == "proxies.check_failed")
            ProxiesStatus.Clear();
    }

    private async Task CopyProxy(ProxyItem? item)
    {
        var clipboard = _mainWindow?.Clipboard;
        if (item == null || clipboard == null) return;
        try
        {
            await clipboard.SetTextAsync(item.Parsed.ToUrl());
            ProxiesStatus.Set("proxies.copied", StatusKind.Success, item.Type);
        }
        catch (Exception ex)
        {
            AppLog.Warn("proxy copy failed: " + ex.GetType().Name);
            ProxiesStatus.Set("proxies.copy_failed", StatusKind.Warning);
        }
    }
}
