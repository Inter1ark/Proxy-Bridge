using System;
using System.Globalization;
using System.Threading.Tasks;
using System.Windows.Input;
using ProxyBridge.GUI.Services;

namespace ProxyBridge.GUI.ViewModels;

/// <summary>
/// A page whose tool lives on the site ("Карты и номера": the cards cabinet; "ProxyBridge AI": the chat). One button
/// asks the server for a one-time sign-in link for the licence key and opens it in the browser at once, so the
/// visitor is signed in without typing anything. The link is never kept: not in a field, not in the log.
/// </summary>
public sealed class SiteLinkViewModel : ViewModelBase
{
    private readonly SiteLinkService _api = SiteLinkService.Instance;
    private readonly string _place;         // cabinet | chat
    private readonly bool _withPrices;
    private bool _busy;
    private bool _showPlain;
    private bool _pricesLoading;
    private CardPrices _prices = new();

    public SiteLinkViewModel(string place, bool withCardPrices = false)
    {
        _place = place;
        _withPrices = withCardPrices;
        OpenCommand = new RelayCommand(async () => await OpenAsync());
        OpenPlainCommand = new RelayCommand(OpenPlain);
        I18n.Instance.LanguageChanged += () => { Status.Refresh(); OnPropertyChanged(nameof(PriceLine)); };
    }

    public LocStatus Status { get; } = new();
    public ICommand OpenCommand { get; }
    public ICommand OpenPlainCommand { get; }

    public bool IsBusy => _busy;
    public bool NotBusy => !_busy;
    /// <summary>The sign-in link failed: the page offers to open the site without the sign-in.</summary>
    public bool ShowPlain => _showPlain;
    public bool HasPrices => _prices.IsLoaded;
    public string PriceLine => _prices.IsLoaded
        ? I18n.T("cards.price_line", Rub(_prices.IssueRub), Usd(_prices.IssueUsd),
            _prices.UsdRub.ToString("0.00", I18n.Instance.Culture), _prices.LoadFeePct.ToString("0.##", I18n.Instance.Culture))
        : "";

    /// <summary>The page became visible: the price line is read again (the browser is opened by the button only).</summary>
    public async Task OnShownAsync()
    {
        if (!_withPrices || _pricesLoading) return;
        _pricesLoading = true;
        try
        {
            var prices = await _api.GetCardPricesAsync();
            if (prices.IsLoaded) _prices = prices;
        }
        catch (SiteLinkException)
        {
            // no price line then; an older one stays
        }
        finally
        {
            _pricesLoading = false;
            OnPropertyChanged(nameof(HasPrices));
            OnPropertyChanged(nameof(PriceLine));
        }
    }

    private async Task OpenAsync()
    {
        if (_busy) return;          // a second click while the link is on its way opens nothing
        _busy = true;
        _showPlain = false;
        Status.Clear();
        Raise();
        try
        {
            string key;
            string hwid;
            try
            {
                key = (LicenseService.Instance.GetCachedState().Key ?? "").Trim();
                hwid = LicenseService.Instance.GetHwid();
            }
            catch (Exception ex)
            {
                AppLog.Warn("site link: cannot read the licence: " + ex.GetType().Name);
                key = "";
                hwid = "";
            }
            if (key.Length == 0)
            {
                // no key in the program: the plain page, the visitor signs in there
                Launch(_api.PlainUrl(_place));
                return;
            }
            var (url, _) = await _api.GetKeyLinkAsync(key, hwid, _place);
            Launch(url);
        }
        catch (SiteLinkException ex)
        {
            Status.Set(ex.Code switch
            {
                "network" => "store.err.network",
                "not_found" or "revoked" or "expired" or "not_activated" or "too_often" or "blocked" => "sitelink.err." + ex.Code,
                _ => "sitelink.err.server"
            }, StatusKind.Warning);
            _showPlain = true;
        }
        finally
        {
            _busy = false;
            Raise();
        }
    }

    private void OpenPlain()
    {
        if (_busy) return;
        Launch(_api.PlainUrl(_place));
    }

    /// <summary>The system browser, through the helper the rest of the program uses.</summary>
    private void Launch(string url)
    {
        if (AutoUpdateService.OpenUrl(url)) return;
        Status.Set("sitelink.err.browser", StatusKind.Warning);
        _showPlain = true;
    }

    private void Raise()
    {
        OnPropertyChanged(nameof(IsBusy));
        OnPropertyChanged(nameof(NotBusy));
        OnPropertyChanged(nameof(ShowPlain));
    }

    private static string Rub(double n) => Math.Round(n).ToString("N0", CultureInfo.GetCultureInfo("ru-RU")) + " ₽";
    private static string Usd(double n) => "$" + n.ToString(n == Math.Floor(n) ? "0" : "0.00", CultureInfo.InvariantCulture);
}
