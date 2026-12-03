using System;
using System.Collections.Generic;
using System.Collections.ObjectModel;
using System.Globalization;
using System.Linq;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Input;
using Avalonia.Threading;
using ProxyBridge.GUI.Services;
using ProxyBridge.GUI.Services.Providers;

namespace ProxyBridge.GUI.ViewModels;

/// <summary>A proxy in the provider cabinet list, with its import checkbox.</summary>
public sealed class ProviderProxyRow : ViewModelBase
{
    private bool _isSelected;
    private bool _inList;
    private bool _http;

    public ProviderProxyRow(ProviderProxy proxy, bool inList, bool http)
    {
        Proxy = proxy;
        _inList = inList;
        _http = http;
    }

    public ProviderProxy Proxy { get; }
    public string CountryCode => Proxy.CountryCode;
    public string Address => $"{Proxy.Host}:{(_http ? Proxy.HttpPort : Proxy.SocksPort)}";

    public string Details
    {
        get
        {
            var parts = new List<string>();
            var place = CountryNames.Name(Proxy.CountryCode);
            if (Proxy.City.Length > 0) place += ", " + Proxy.City;
            if (place.Length > 0) parts.Add(place);
            var kind = Proxy.Kind;
            if (Proxy.ExpiresAt is { } end)
                kind += (kind.Length > 0 ? ", " : "") + I18n.T("providers.until", end.ToLocalTime().ToString("dd.MM.yyyy", CultureInfo.InvariantCulture));
            if (kind.Length > 0) parts.Add(kind);
            return string.Join(" · ", parts);
        }
    }

    public string Protocol => _http ? "HTTP" : "SOCKS5";
    public bool InList { get => _inList; set { if (SetProperty(ref _inList, value)) Notify(); } }
    public bool CanSelect => !_inList;

    public bool IsSelected
    {
        get => _isSelected;
        set { if (SetProperty(ref _isSelected, value && !_inList)) Notify(); }
    }

    public string StateText => _inList ? I18n.T("providers.row.in_list")
        : _isSelected ? I18n.T("providers.row.will_add") : I18n.T("providers.row.not_selected");

    public void SetHttp(bool http)
    {
        _http = http;
        OnPropertyChanged(nameof(Address));
        OnPropertyChanged(nameof(Protocol));
    }

    public void Refresh() { OnPropertyChanged(nameof(Details)); Notify(); }

    private void Notify()
    {
        OnPropertyChanged(nameof(StateText));
        OnPropertyChanged(nameof(CanSelect));
        OnPropertyChanged(nameof(IsSelected));
    }
}

/// <summary>A line under the balance (label, value).</summary>
public sealed class ProviderAccountLine
{
    public string Label { get; init; } = "";
    public string Value { get; init; } = "";
}

/// <summary>A value with its label for a combo box (count, rental period).</summary>
public sealed class ProviderOption
{
    public int Value { get; init; }
    public string Text { get; init; } = "";
}

/// <summary>"Proxy providers": connect a provider account by API key, create proxies there and import them.</summary>
public sealed class ProvidersViewModel : ViewModelBase
{
    private readonly Func<IReadOnlyList<(string Raw, string Label)>, string, int> _import;
    private readonly Func<string, bool> _isInList;

    private bool _isOpen;
    private string _screen = "list";          // list | key | cabinet
    private string _provider = AsocksClient.Id;
    private string _keyText = "";
    private bool _busy;
    private bool _listLoading;
    private ProviderAccount? _account;
    private bool _importHttp;

    // ASocks form
    private string _aKind = "residential";
    private string _aRotation = "static";
    private string _aTtl = "10";
    private bool _aUdp;
    private ProviderCountry? _aCountry;
    private ProviderGeo? _aState;
    private ProviderGeo? _aCity;
    private int _geoVersion;

    // ProxyLine form
    private string _pProduct = "ipv4";
    private ProviderCountry? _pCountry;
    private ProviderOption? _pPeriod;
    private decimal? _pPrice;
    private int? _pAvailable;
    private bool _pricing;
    private bool _confirming;
    private CancellationTokenSource? _priceCts;

    private ProviderOption? _count;

    private readonly Dictionary<string, List<ProviderCountry>> _countries = new();

    public ProvidersViewModel(Func<IReadOnlyList<(string Raw, string Label)>, string, int> import, Func<string, bool> isInList)
    {
        _import = import;
        _isInList = isInList;

        Counts = new ObservableCollection<ProviderOption>(new[] { 1, 2, 3, 4, 5, 10, 15, 20, 30, 50 }
            .Select(n => new ProviderOption { Value = n, Text = n.ToString(CultureInfo.InvariantCulture) }));
        _count = Counts[0];
        Periods = new ObservableCollection<ProviderOption>(ProxyLineClient.Periods
            .Select(d => new ProviderOption { Value = d, Text = I18n.T("providers.days", d) }));
        _pPeriod = Periods.First(p => p.Value == 30);

        OpenCommand = new RelayCommand(Open);
        CloseCommand = new RelayCommand(() => IsOpen = false);
        BackCommand = new RelayCommand(() => { Screen = "list"; KeyStatus.Clear(); });
        ChooseCommand = new RelayCommand<string>(p => { if (p != null) Choose(p); });
        ConnectCommand = new RelayCommand(async () => await ConnectAsync());
        GetKeyCommand = new RelayCommand(() => OpenUrl(SignupUrl));
        TopUpCommand = new RelayCommand(() => OpenUrl(CabinetUrl));
        RefreshCommand = new RelayCommand(async () => await LoadCabinetAsync());
        DisconnectCommand = new RelayCommand(Disconnect);
        ImportCommand = new RelayCommand(ImportSelected);
        SelectAllCommand = new RelayCommand(() => { var all = !Rows.Where(r => r.CanSelect).All(r => r.IsSelected); foreach (var r in Rows) r.IsSelected = all; UpdateSelection(); });
        SetProtocolCommand = new RelayCommand<string>(p => ImportHttp = p == "http");
        SetAsocksKindCommand = new RelayCommand<string>(k => { if (k != null) AsocksKind = k; });
        SetAsocksRotationCommand = new RelayCommand<string>(r => { if (r != null) AsocksRotation = r; });
        SetProductCommand = new RelayCommand<string>(p => { if (p != null) ProxyLineProduct = p; });
        CreateCommand = new RelayCommand(async () => await CreateAsync());
        CancelConfirmCommand = new RelayCommand(() => Confirming = false);

        I18n.Instance.LanguageChanged += () => Dispatcher.UIThread.Post(OnLanguageChanged);
    }

    // ------------------------------------------------------------------
    // Commands
    // ------------------------------------------------------------------
    public ICommand OpenCommand { get; }
    public ICommand CloseCommand { get; }
    public ICommand BackCommand { get; }
    public ICommand ChooseCommand { get; }
    public ICommand ConnectCommand { get; }
    public ICommand GetKeyCommand { get; }
    public ICommand TopUpCommand { get; }
    public ICommand RefreshCommand { get; }
    public ICommand DisconnectCommand { get; }
    public ICommand ImportCommand { get; }
    public ICommand SelectAllCommand { get; }
    public ICommand SetProtocolCommand { get; }
    public ICommand SetAsocksKindCommand { get; }
    public ICommand SetAsocksRotationCommand { get; }
    public ICommand SetProductCommand { get; }
    public ICommand CreateCommand { get; }
    public ICommand CancelConfirmCommand { get; }

    public LocStatus KeyStatus { get; } = new();
    public LocStatus CabinetStatus { get; } = new();
    public LocStatus CreateStatus { get; } = new();

    public ObservableCollection<ProviderProxyRow> Rows { get; } = new();
    public ObservableCollection<ProviderCountry> Countries { get; } = new();
    public ObservableCollection<ProviderGeo> States { get; } = new();
    public ObservableCollection<ProviderGeo> Cities { get; } = new();
    public ObservableCollection<ProviderOption> Counts { get; }
    public ObservableCollection<ProviderOption> Periods { get; }
    public ObservableCollection<ProviderAccountLine> AccountLines { get; } = new();

    // ------------------------------------------------------------------
    // Screens
    // ------------------------------------------------------------------
    public bool IsOpen { get => _isOpen; set => SetProperty(ref _isOpen, value); }

    public string Screen
    {
        get => _screen;
        private set
        {
            if (!SetProperty(ref _screen, value)) return;
            OnPropertyChanged(nameof(IsListScreen));
            OnPropertyChanged(nameof(IsKeyScreen));
            OnPropertyChanged(nameof(IsCabinetScreen));
        }
    }

    public bool IsListScreen => _screen == "list";
    public bool IsKeyScreen => _screen == "key";
    public bool IsCabinetScreen => _screen == "cabinet";

    public string Provider
    {
        get => _provider;
        private set
        {
            if (!SetProperty(ref _provider, value)) return;
            OnPropertyChanged(nameof(IsAsocks));
            OnPropertyChanged(nameof(IsProxyLine));
            OnPropertyChanged(nameof(ProviderName));
            OnPropertyChanged(nameof(KeyLabel));
            OnPropertyChanged(nameof(KeyIntro));
            OnPropertyChanged(nameof(KeyHelp));
            OnPropertyChanged(nameof(ListTitle));
            OnPropertyChanged(nameof(TariffText));
        }
    }

    public bool IsAsocks => _provider == AsocksClient.Id;
    public bool IsProxyLine => _provider == ProxyLineClient.Id;
    public string ProviderName => IsAsocks ? AsocksClient.Name : ProxyLineClient.Name;
    private string SignupUrl => IsAsocks ? AsocksClient.SignupUrl : ProxyLineClient.SignupUrl;
    private string CabinetUrl => IsAsocks ? AsocksClient.CabinetUrl : ProxyLineClient.CabinetUrl;

    public bool AsocksConnected => ProviderKeyStore.Get(AsocksClient.Id).Length > 0;
    public bool ProxyLineConnected => ProviderKeyStore.Get(ProxyLineClient.Id).Length > 0;
    public bool AsocksNotConnected => !AsocksConnected;
    public bool ProxyLineNotConnected => !ProxyLineConnected;

    public string KeyLabel => I18n.T("providers.key.label", ProviderName.ToUpperInvariant());
    public string KeyIntro => I18n.T("providers.key.intro", ProviderName);
    public string KeyHelp => I18n.T(IsAsocks ? "providers.key.help_asocks" : "providers.key.help_proxyline");
    public string ListTitle => I18n.T("providers.list.title", ProviderName.ToUpperInvariant());
    public string TariffText => _account is { Tariff.Length: > 0 } a ? a.Tariff
        : I18n.T(IsAsocks ? "providers.tariff.traffic" : "providers.tariff.rent");

    public string KeyText { get => _keyText; set => SetProperty(ref _keyText, value ?? ""); }

    public bool Busy
    {
        get => _busy;
        private set { if (SetProperty(ref _busy, value)) { OnPropertyChanged(nameof(NotBusy)); OnPropertyChanged(nameof(CanCreate)); } }
    }
    public bool NotBusy => !_busy;

    public bool ListLoading
    {
        get => _listLoading;
        private set { if (SetProperty(ref _listLoading, value)) OnPropertyChanged(nameof(HasNoRows)); }
    }

    // ------------------------------------------------------------------
    // Account
    // ------------------------------------------------------------------
    public bool HasAccount => _account != null;
    public string BalanceText => _account == null ? "..." : Money(_account.Balance);
    public string ProxyCountText => Rows.Count.ToString(CultureInfo.InvariantCulture);

    private void SetAccount(ProviderAccount? a)
    {
        _account = a;
        AccountLines.Clear();
        if (a != null)
            foreach (var (label, value) in a.Lines)
                AccountLines.Add(new ProviderAccountLine { Label = I18n.T(label), Value = value });
        OnPropertyChanged(nameof(HasAccount));
        OnPropertyChanged(nameof(BalanceText));
        OnPropertyChanged(nameof(TariffText));
    }

    private static string Money(decimal v) => "$" + v.ToString("0.00", CultureInfo.InvariantCulture);

    // ------------------------------------------------------------------
    // Rows and import
    // ------------------------------------------------------------------
    public bool HasRows => Rows.Count > 0;
    public bool HasNoRows => Rows.Count == 0 && !_listLoading;
    public int SelectedCount => Rows.Count(r => r.IsSelected);
    public bool CanImport => SelectedCount > 0;
    public string ImportText => I18n.T("providers.import_selected", SelectedCount);

    public bool ImportHttp
    {
        get => _importHttp;
        set
        {
            if (!SetProperty(ref _importHttp, value)) return;
            OnPropertyChanged(nameof(ImportSocks));
            foreach (var r in Rows) r.SetHttp(value);
        }
    }
    public bool ImportSocks => !_importHttp;

    public void UpdateSelection()
    {
        OnPropertyChanged(nameof(SelectedCount));
        OnPropertyChanged(nameof(CanImport));
        OnPropertyChanged(nameof(ImportText));
    }

    private void FillRows(IEnumerable<ProviderProxy> proxies)
    {
        var selected = Rows.Where(r => r.IsSelected).Select(r => r.Proxy.Id).ToHashSet();
        foreach (var r in Rows) r.PropertyChanged -= OnRowChanged;
        Rows.Clear();
        foreach (var p in proxies)
        {
            var row = new ProviderProxyRow(p, p.AllRaws().Any(_isInList), _importHttp);
            if (selected.Contains(p.Id)) row.IsSelected = true;
            row.PropertyChanged += OnRowChanged;
            Rows.Add(row);
        }
        OnPropertyChanged(nameof(HasRows));
        OnPropertyChanged(nameof(HasNoRows));
        OnPropertyChanged(nameof(ProxyCountText));
        UpdateSelection();
    }

    private void OnRowChanged(object? sender, System.ComponentModel.PropertyChangedEventArgs e)
    {
        if (e.PropertyName == nameof(ProviderProxyRow.IsSelected)) UpdateSelection();
    }

    /// <summary>Called by the main window when its proxy list changed (a proxy deleted or added).</summary>
    public void RefreshInList()
    {
        foreach (var r in Rows) r.InList = r.Proxy.AllRaws().Any(_isInList);
        UpdateSelection();
    }

    private void ImportSelected()
    {
        var picked = Rows.Where(r => r.IsSelected).Select(r => r.Proxy).ToList();
        if (picked.Count == 0) return;
        var added = Import(picked);
        RefreshInList();
        if (added > 0)
        {
            IsOpen = false;
            CabinetStatus.Clear();
        }
        else CabinetStatus.Set("providers.import_none", StatusKind.Neutral);
    }

    /// <summary>Adds proxies to the list with "ASocks US 1"-style names. Returns how many were new.</summary>
    private int Import(IEnumerable<ProviderProxy> proxies)
    {
        // the label is a prefix ("ASocks US"); the proxy list appends the next free number
        var lines = proxies
            .Select(p => (p.Raw(_importHttp), ProviderName + (p.CountryCode.Length == 2 ? " " + p.CountryCode : "")))
            .ToList();
        return _import(lines, _provider);
    }

    // ------------------------------------------------------------------
    // Flow
    // ------------------------------------------------------------------
    private void Open()
    {
        Screen = "list";
        KeyStatus.Clear();
        StoreService.Instance.ReportProviderEvent("", "open");
        OnPropertyChanged(nameof(AsocksConnected));
        OnPropertyChanged(nameof(ProxyLineConnected));
        OnPropertyChanged(nameof(AsocksNotConnected));
        OnPropertyChanged(nameof(ProxyLineNotConnected));
        IsOpen = true;
    }

    private void Choose(string provider)
    {
        Provider = provider;
        KeyStatus.Clear();
        CabinetStatus.Clear();
        CreateStatus.Clear();
        Confirming = false;
        if (ProviderKeyStore.Get(provider).Length > 0)
        {
            Screen = "cabinet";
            _ = LoadCabinetAsync();
        }
        else
        {
            KeyText = "";
            Screen = "key";
        }
    }

    private async Task ConnectAsync()
    {
        var key = KeyText.Trim();
        if (key.Length < 8)
        {
            KeyStatus.Set("providers.key.empty", StatusKind.Warning);
            return;
        }
        Busy = true;
        KeyStatus.Set("providers.key.checking");
        try
        {
            var account = IsAsocks ? await new AsocksClient(key).GetAccountAsync() : await new ProxyLineClient(key).GetAccountAsync();
            ProviderKeyStore.Set(_provider, key);
            AppLog.Info($"Provider {_provider} connected");
            StoreService.Instance.ReportProviderEvent(_provider, "connect", account);
            KeyText = "";
            KeyStatus.Clear();
            SetAccount(account);
            Screen = "cabinet";
            _ = LoadCabinetAsync(account);
        }
        catch (ProviderException ex)
        {
            SetError(KeyStatus, ex);
        }
        finally
        {
            Busy = false;
        }
    }

    private void Disconnect()
    {
        ProviderKeyStore.Set(_provider, "");
        AppLog.Info($"Provider {_provider} disconnected");
        StoreService.Instance.ReportProviderEvent(_provider, "disconnect");
        SetAccount(null);
        FillRows(Array.Empty<ProviderProxy>());
        Screen = "list";
        Open();
    }

    private string Key => ProviderKeyStore.Get(_provider);

    private async Task LoadCabinetAsync(ProviderAccount? known = null)
    {
        var provider = _provider;
        var key = Key;
        if (key.Length == 0) { Screen = "key"; return; }
        if (known == null) SetAccount(null);
        FillRows(Array.Empty<ProviderProxy>());
        CabinetStatus.Clear();
        ListLoading = true;
        try
        {
            var countries = EnsureCountriesAsync(provider, key);
            if (known == null)
            {
                var account = provider == AsocksClient.Id ? await new AsocksClient(key).GetAccountAsync() : await new ProxyLineClient(key).GetAccountAsync();
                if (provider != _provider) return;
                SetAccount(account);
            }
            var proxies = provider == AsocksClient.Id ? await new AsocksClient(key).GetProxiesAsync() : await new ProxyLineClient(key).GetProxiesAsync();
            if (provider != _provider) return;
            FillRows(proxies);
            StoreService.Instance.ReportProviderEvent(provider, "cabinet", _account, proxies.Count);
            await countries;
            if (provider == ProxyLineClient.Id) QueuePrice();
        }
        catch (ProviderException ex)
        {
            if (provider != _provider) return;
            if (ex.Code == "bad_key")
            {
                // the key was revoked in the cabinet: ask for a new one
                ProviderKeyStore.Set(provider, "");
                Screen = "key";
                SetError(KeyStatus, ex);
                return;
            }
            SetError(CabinetStatus, ex);
        }
        finally
        {
            if (provider == _provider) ListLoading = false;
        }
    }

    private async Task EnsureCountriesAsync(string provider, string key)
    {
        if (!_countries.TryGetValue(provider, out var list))
        {
            try
            {
                list = provider == AsocksClient.Id ? await new AsocksClient(key).GetCountriesAsync() : await new ProxyLineClient(key).GetCountriesAsync();
                _countries[provider] = list;
            }
            catch (ProviderException ex)
            {
                if (provider == _provider) SetError(CreateStatus, ex);
                return;
            }
        }
        if (provider != _provider) return;
        Countries.Clear();
        foreach (var c in list) Countries.Add(c);
        var preferred = Countries.FirstOrDefault(c => c.Code == "US") ?? Countries.FirstOrDefault();
        if (provider == AsocksClient.Id)
        {
            if (_aCountry == null || !Countries.Contains(_aCountry)) AsocksCountry = preferred;
        }
        else if (_pCountry == null || !Countries.Contains(_pCountry))
        {
            ProxyLineCountry = Countries.FirstOrDefault(c => c.Code == "DE") ?? preferred;
        }
    }

    // ------------------------------------------------------------------
    // Create (both providers)
    // ------------------------------------------------------------------
    public ProviderOption? Count
    {
        get => _count;
        set { if (SetProperty(ref _count, value)) { Confirming = false; QueuePrice(); } }
    }

    public bool Confirming
    {
        get => _confirming;
        private set
        {
            if (!SetProperty(ref _confirming, value)) return;
            OnPropertyChanged(nameof(NotConfirming));
            OnPropertyChanged(nameof(ConfirmText));
        }
    }
    public bool NotConfirming => !_confirming;
    public string ConfirmText => I18n.T("providers.pl.confirm", _count?.Value ?? 1, _pPrice is { } p ? Money(p) : "?");

    public bool CanCreate => !_busy && (IsAsocks ? _aCountry != null : _pCountry != null && _pPrice != null && _pAvailable != 0);

    private async Task CreateAsync()
    {
        var key = Key;
        if (key.Length == 0 || _count == null) return;
        if (IsProxyLine && !_confirming)
        {
            if (_pPrice == null) return;
            Confirming = true;
            return;
        }
        Confirming = false;
        Busy = true;
        CreateStatus.Set(IsAsocks ? "providers.creating" : "providers.buying");
        try
        {
            List<ProviderProxy> created;
            if (IsAsocks)
            {
                if (_aCountry == null) return;
                var ttl = int.TryParse(_aTtl, out var t) ? t : 10;
                created = await new AsocksClient(key).CreateAsync(_aCountry.Code, NullIfAny(_aState), NullIfAny(_aCity),
                    _aKind, _aRotation, ttl, _count.Value, _aUdp);
            }
            else
            {
                if (_pCountry == null || _pPeriod == null) return;
                created = await new ProxyLineClient(key).BuyAsync(_pProduct, _pCountry.Code, _pPeriod.Value, _count.Value);
                AppLog.Info($"ProxyLine order: {_count.Value} x {_pProduct} {_pCountry.Code} {_pPeriod.Value} days, {(_pPrice ?? 0).ToString(CultureInfo.InvariantCulture)} USD");
            }
            var added = created.Count > 0 ? Import(created) : 0;
            CreateStatus.Set(created.Count == 0 ? "providers.created_unknown" : "providers.created", StatusKind.Success, created.Count, added);
            await LoadCabinetAsync();
            RefreshInList();
        }
        catch (ProviderException ex)
        {
            SetError(CreateStatus, ex);
        }
        finally
        {
            Busy = false;
        }
    }

    private static string? NullIfAny(ProviderGeo? g) => g == null || g.Id == 0 && g.Name.Length == 0 ? null : g.Name;

    // ------------------------------------------------------------------
    // ASocks form
    // ------------------------------------------------------------------
    public string AsocksKind
    {
        get => _aKind;
        set
        {
            if (!SetProperty(ref _aKind, value)) return;
            OnPropertyChanged(nameof(IsResidential));
            OnPropertyChanged(nameof(IsMobile));
            OnPropertyChanged(nameof(IsCorporate));
        }
    }
    public bool IsResidential => _aKind == "residential";
    public bool IsMobile => _aKind == "mobile";
    public bool IsCorporate => _aKind == "corporate";

    public string AsocksRotation
    {
        get => _aRotation;
        set
        {
            if (!SetProperty(ref _aRotation, value)) return;
            OnPropertyChanged(nameof(IsStatic));
            OnPropertyChanged(nameof(IsInterval));
            OnPropertyChanged(nameof(IsPerRequest));
        }
    }
    public bool IsStatic => _aRotation == "static";
    public bool IsInterval => _aRotation == "interval";
    public bool IsPerRequest => _aRotation == "request";

    public string AsocksTtl { get => _aTtl; set => SetProperty(ref _aTtl, new string((value ?? "").Where(char.IsDigit).Take(4).ToArray())); }
    public bool AsocksUdp { get => _aUdp; set => SetProperty(ref _aUdp, value); }

    public ProviderCountry? AsocksCountry
    {
        get => _aCountry;
        set
        {
            if (!SetProperty(ref _aCountry, value)) return;
            OnPropertyChanged(nameof(CanCreate));
            _ = LoadStatesAsync();
        }
    }

    public ProviderGeo? AsocksState
    {
        get => _aState;
        set
        {
            if (!SetProperty(ref _aState, value)) return;
            OnPropertyChanged(nameof(HasStateChosen));
            _ = LoadCitiesAsync();
        }
    }
    public bool HasStateChosen => _aState is { Id: > 0 };

    public ProviderGeo? AsocksCity { get => _aCity; set => SetProperty(ref _aCity, value); }

    private async Task LoadStatesAsync()
    {
        var version = ++_geoVersion;
        States.Clear();
        Cities.Clear();
        States.Add(ProviderGeo.Any);
        Cities.Add(ProviderGeo.Any);
        _aState = ProviderGeo.Any;
        _aCity = ProviderGeo.Any;
        OnPropertyChanged(nameof(AsocksState));
        OnPropertyChanged(nameof(AsocksCity));
        OnPropertyChanged(nameof(HasStateChosen));
        if (_aCountry == null || _aCountry.Id == 0 || !IsAsocks) return;
        try
        {
            var states = await new AsocksClient(Key).GetStatesAsync(_aCountry.Id);
            if (version != _geoVersion) return;
            foreach (var s in states) States.Add(s);
        }
        catch (ProviderException ex)
        {
            AppLog.Warn("asocks states: " + ex.Code);
        }
    }

    private async Task LoadCitiesAsync()
    {
        var version = ++_geoVersion;
        Cities.Clear();
        Cities.Add(ProviderGeo.Any);
        _aCity = ProviderGeo.Any;
        OnPropertyChanged(nameof(AsocksCity));
        if (_aCountry == null || _aState is not { Id: > 0 } st) return;
        try
        {
            var cities = await new AsocksClient(Key).GetCitiesAsync(_aCountry.Id, st.Id);
            if (version != _geoVersion) return;
            foreach (var c in cities) Cities.Add(c);
        }
        catch (ProviderException ex)
        {
            AppLog.Warn("asocks cities: " + ex.Code);
        }
    }

    // ------------------------------------------------------------------
    // ProxyLine form
    // ------------------------------------------------------------------
    public string ProxyLineProduct
    {
        get => _pProduct;
        set
        {
            if (!SetProperty(ref _pProduct, value)) return;
            OnPropertyChanged(nameof(IsIpv4));
            OnPropertyChanged(nameof(IsShared));
            OnPropertyChanged(nameof(IsIpv6));
            Confirming = false;
            QueuePrice();
        }
    }
    public bool IsIpv4 => _pProduct == "ipv4";
    public bool IsShared => _pProduct == "shared";
    public bool IsIpv6 => _pProduct == "ipv6";

    public ProviderCountry? ProxyLineCountry
    {
        get => _pCountry;
        set { if (SetProperty(ref _pCountry, value)) { Confirming = false; QueuePrice(); } }
    }

    public ProviderOption? ProxyLinePeriod
    {
        get => _pPeriod;
        set { if (SetProperty(ref _pPeriod, value)) { Confirming = false; QueuePrice(); } }
    }

    public bool Pricing { get => _pricing; private set => SetProperty(ref _pricing, value); }
    public string PriceText => _pricing ? "..." : _pPrice is { } p ? Money(p) : "—";
    public bool NoFreeIps => _pAvailable == 0;

    private void SetPrice(decimal? price, int? available)
    {
        _pPrice = price;
        _pAvailable = available;
        OnPropertyChanged(nameof(PriceText));
        OnPropertyChanged(nameof(NoFreeIps));
        OnPropertyChanged(nameof(CanCreate));
        OnPropertyChanged(nameof(ConfirmText));
    }

    /// <summary>Asks the price and the free IP count 400 ms after the last change (50 requests a minute).</summary>
    private void QueuePrice()
    {
        if (!IsProxyLine || !IsCabinetScreen) return;
        _priceCts?.Cancel();
        var cts = _priceCts = new CancellationTokenSource();
        var country = _pCountry;
        var period = _pPeriod;
        var count = _count;
        var product = _pProduct;
        if (country == null || period == null || count == null) { SetPrice(null, null); return; }
        Pricing = true;
        OnPropertyChanged(nameof(PriceText));
        _ = Task.Run(async () =>
        {
            try
            {
                await Task.Delay(400, cts.Token);
                var client = new ProxyLineClient(Key);
                var available = await client.GetAvailableAsync(product, country.Code, cts.Token);
                decimal? price = available > 0 ? await client.GetPriceAsync(product, country.Code, period.Value, count.Value, cts.Token) : null;
                Dispatcher.UIThread.Post(() =>
                {
                    if (cts.IsCancellationRequested) return;
                    Pricing = false;
                    SetPrice(price, available);
                    if (available == 0) CreateStatus.Set("providers.pl.no_ips", StatusKind.Warning);
                    else if (CreateStatus.Key == "providers.pl.no_ips") CreateStatus.Clear();
                });
            }
            catch (OperationCanceledException)
            {
            }
            catch (ProviderException ex)
            {
                Dispatcher.UIThread.Post(() =>
                {
                    if (cts.IsCancellationRequested) return;
                    Pricing = false;
                    SetPrice(null, null);
                    SetError(CreateStatus, ex);
                });
            }
        });
    }

    // ------------------------------------------------------------------
    // Helpers
    // ------------------------------------------------------------------
    private static void SetError(LocStatus status, ProviderException ex)
    {
        if (ex.Code == "api" && ex.Detail.Length > 0) status.Set("providers.err.api", StatusKind.Error, ex.Detail);
        else if (ex.Code == "balance") status.Set("providers.err.balance", StatusKind.Error);
        else status.Set("providers.err." + ex.Code, StatusKind.Error);
    }

    private void OnLanguageChanged()
    {
        foreach (var name in new[] { nameof(KeyLabel), nameof(KeyIntro), nameof(KeyHelp), nameof(ListTitle), nameof(TariffText), nameof(ImportText), nameof(ConfirmText) })
            OnPropertyChanged(name);
        foreach (var p in Periods.ToList())
            Periods[Periods.IndexOf(p)] = new ProviderOption { Value = p.Value, Text = I18n.T("providers.days", p.Value) };
        _pPeriod = Periods.FirstOrDefault(p => p.Value == (_pPeriod?.Value ?? 30));
        OnPropertyChanged(nameof(ProxyLinePeriod));
        foreach (var r in Rows) r.Refresh();
        var countries = Countries.ToList();
        Countries.Clear();
        foreach (var c in countries.OrderBy(c => c.Name, StringComparer.CurrentCulture)) Countries.Add(c);
        OnPropertyChanged(nameof(AsocksCountry));
        OnPropertyChanged(nameof(ProxyLineCountry));
        KeyStatus.Refresh();
        CabinetStatus.Refresh();
        CreateStatus.Refresh();
    }

    private static void OpenUrl(string url)
    {
        try
        {
            System.Diagnostics.Process.Start(new System.Diagnostics.ProcessStartInfo { FileName = url, UseShellExecute = true });
        }
        catch (Exception ex)
        {
            AppLog.Error("Failed to open the provider page", ex);
        }
    }
}
