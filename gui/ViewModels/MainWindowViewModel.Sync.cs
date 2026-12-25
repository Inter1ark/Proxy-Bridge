using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.Text.Json.Nodes;
using System.Threading.Tasks;
using Avalonia.Threading;
using ProxyBridge.GUI.Services;

namespace ProxyBridge.GUI.ViewModels;

/// <summary>
/// Proxy list sync between the devices of one license (owner, 13.12): the list added on the PC shows up on
/// the phone and back, deletions and renames too. The server merges by "last change wins" per proxy; this
/// side remembers when each proxy was changed here (ProxySyncStamps) and what was deleted (ProxySyncDeleted).
/// </summary>
public partial class MainWindowViewModel
{
    private readonly Dictionary<string, string> _syncStamps = new(StringComparer.Ordinal);
    private readonly Dictionary<string, string> _syncDeleted = new(StringComparer.Ordinal);
    private DispatcherTimer? _syncSoonTimer;
    private DispatcherTimer? _syncPeriodicTimer;
    private bool _syncing;
    private bool _syncAgain;
    private bool _applyingSync;

    private static string NowIso() => DateTime.UtcNow.ToString("yyyy-MM-dd'T'HH:mm:ss'Z'", CultureInfo.InvariantCulture);

    private void StartProxySync()
    {
        _syncSoonTimer = new DispatcherTimer { Interval = TimeSpan.FromSeconds(2) };
        _syncSoonTimer.Tick += async (_, _) =>
        {
            _syncSoonTimer.Stop();
            await SyncProxiesAsync();
        };
        _syncPeriodicTimer = new DispatcherTimer { Interval = TimeSpan.FromMinutes(5) };
        _syncPeriodicTimer.Tick += async (_, _) => await SyncProxiesAsync();
        _syncPeriodicTimer.Start();
        Dispatcher.UIThread.Post(async () => await SyncProxiesAsync());
    }

    /// <summary>Sync a moment after a local change, so several quick edits go in one request.</summary>
    private void ScheduleProxySync()
    {
        if (_syncing) { _syncAgain = true; return; }
        if (_syncSoonTimer == null) return;
        _syncSoonTimer.Stop();
        _syncSoonTimer.Start();
    }

    private void LoadSyncState(AppConfig config, ICollection<string> proxies)
    {
        _syncStamps.Clear();
        foreach (var kv in config.ProxySyncStamps ?? new())
            if (proxies.Contains(kv.Key) && !string.IsNullOrWhiteSpace(kv.Value)) _syncStamps[kv.Key] = kv.Value;
        _syncDeleted.Clear();
        foreach (var kv in config.ProxySyncDeleted ?? new())
            if (!proxies.Contains(kv.Key) && !string.IsNullOrWhiteSpace(kv.Value)) _syncDeleted[kv.Key] = kv.Value;
    }

    /// <summary>
    /// Called by SaveSettings with the list as it was saved before and as it is now: stamps the proxies the
    /// user added or renamed here and remembers the deleted ones. Returns true when something changed.
    /// </summary>
    private bool StampLocalChanges(IList<string> before, IDictionary<string, string> labelsBefore,
                                   IList<string> now, IDictionary<string, string> labelsNow)
    {
        if (_applyingSync) return false;
        var stamp = NowIso();
        var beforeSet = new HashSet<string>(before, StringComparer.Ordinal);
        var nowSet = new HashSet<string>(now, StringComparer.Ordinal);
        var changed = false;
        foreach (var raw in now)
        {
            labelsBefore.TryGetValue(raw, out var lb);
            labelsNow.TryGetValue(raw, out var ln);
            if (!beforeSet.Contains(raw) || (lb ?? "") != (ln ?? ""))
            {
                _syncStamps[raw] = stamp;
                _syncDeleted.Remove(raw);
                changed = true;
            }
        }
        foreach (var raw in before)
        {
            if (nowSet.Contains(raw)) continue;
            _syncDeleted[raw] = stamp;
            _syncStamps.Remove(raw);
            changed = true;
        }
        return changed;
    }

    private async Task SyncProxiesAsync()
    {
        if (!_license.HasKey) return;
        if (_syncing) { _syncAgain = true; return; }
        _syncing = true;
        try
        {
            do
            {
                _syncAgain = false;
                var sentLive = Proxies.Select(p => p.Raw).ToList();
                var sentDeleted = new Dictionary<string, string>(_syncDeleted, StringComparer.Ordinal);
                var items = new JsonArray();
                foreach (var raw in sentLive)
                {
                    items.Add(new JsonObject
                    {
                        ["url"] = raw,
                        ["label"] = _proxyLabels.TryGetValue(raw, out var l) ? l : "",
                        ["source"] = _proxySources.TryGetValue(raw, out var s) ? s : "",
                        ["updated_at"] = _syncStamps.TryGetValue(raw, out var t) ? t : "",
                        ["deleted"] = false
                    });
                }
                foreach (var kv in sentDeleted)
                    items.Add(new JsonObject { ["url"] = kv.Key, ["updated_at"] = kv.Value, ["deleted"] = true });

                var result = await LicenseService.Instance.SyncProxiesAsync(items);
                if (result == null) return;
                ApplySyncResult(result, sentLive, sentDeleted);
            } while (_syncAgain);
        }
        catch (Exception ex)
        {
            AppLog.Error("Proxy sync failed", ex);
        }
        finally
        {
            _syncing = false;
        }
    }

    private void ApplySyncResult(JsonObject result, List<string> sentLive, Dictionary<string, string> sentDeleted)
    {
        var ignored = new HashSet<string>(StringComparer.Ordinal);
        if (result["ignored"] is JsonArray ign)
            foreach (var n in ign) if (n?.GetValue<string>() is { } u) ignored.Add(u);

        var server = new List<(string Url, string Label, string Source, string Stamp)>();
        if (result["items"] is JsonArray arr)
        {
            foreach (var n in arr)
            {
                if (n is not JsonObject o || o["deleted"]?.GetValue<bool>() == true) continue;
                var url = (o["url"]?.GetValue<string>() ?? "").Trim();
                if (url.Length == 0) continue;
                server.Add((url, o["label"]?.GetValue<string>() ?? "", o["source"]?.GetValue<string>() ?? "",
                            o["updated_at"]?.GetValue<string>() ?? ""));
            }
        }
        var liveUrls = new HashSet<string>(server.Select(x => x.Url), StringComparer.Ordinal);

        int added = 0, removed = 0, replaced = 0;
        var touchedRules = false;
        _applyingSync = true;
        try
        {
            // deleted on another device, or replaced by the same proxy with a new password or spelling
            foreach (var raw in sentLive)
            {
                if (liveUrls.Contains(raw) || ignored.Contains(raw)) continue;
                var item = FindProxy(raw);
                if (item == null) continue;
                // another device switched the protocol or got a new password: the rules follow the proxy
                // instead of falling back to a direct connection
                var next = server.FirstOrDefault(s => FindProxy(s.Url) == null
                    && ProxyParser.TryParse(s.Url, out var sp) && sp.SameEndpoint(item.Parsed));
                if (next.Url != null && ProxyParser.TryParse(next.Url, out var np))
                {
                    touchedRules |= ReplaceProxyCore(item, next.Url, np).Used;
                    replaced++;
                    continue;
                }
                touchedRules |= RemoveProxyCore(item);
                removed++;
            }
            foreach (var (url, label, source, stamp) in server)
            {
                var item = FindProxy(url);
                var cleanLabel = label.Trim();
                if (item == null)
                {
                    if (!ProxyParser.TryParse(url, out var parsed)) continue;
                    if (cleanLabel.Length > 0) _proxyLabels[url] = cleanLabel; else _proxyLabels.Remove(url);
                    if (source.Length > 0) _proxySources[url] = source;
                    InsertProxy(CreateItem(url, parsed));
                    added++;
                }
                else if (item.Label != cleanLabel && !item.IsEditing)
                {
                    item.Label = cleanLabel;
                    if (cleanLabel.Length > 0) _proxyLabels[url] = cleanLabel; else _proxyLabels.Remove(url);
                }
                if (stamp.Length > 0) _syncStamps[url] = stamp;
            }
            // the server has the deletions that were sent; newer ones made meanwhile stay for the next round
            foreach (var kv in sentDeleted)
                if (_syncDeleted.TryGetValue(kv.Key, out var t) && t == kv.Value) _syncDeleted.Remove(kv.Key);
            SaveSettings();
        }
        finally
        {
            _applyingSync = false;
        }

        if (added > 0 || removed > 0)
        {
            Log($"Proxy sync: {added} added, {removed} removed by other devices of the key");
            Providers.RefreshInList();
            Store.SyncInList();
            if (touchedRules) OnRulesChanged();
            ProxiesStatus.Set("proxies.synced", StatusKind.Neutral, added, removed);
            OnPropertyChanged(nameof(Summary));
        }
        else if (replaced > 0)
        {
            Log($"Proxy sync: {replaced} changed by other devices of the key");
            Providers.RefreshInList();
            Store.SyncInList();
            if (touchedRules) OnRulesChanged();
            ProxiesStatus.Set("proxies.synced_changed", StatusKind.Neutral, replaced);
            OnPropertyChanged(nameof(Summary));
        }
    }
}
