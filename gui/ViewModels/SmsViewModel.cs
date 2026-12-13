using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using System.Windows.Input;
using Avalonia.Controls;
using Avalonia.Threading;
using ProxyBridge.GUI.Services;

namespace ProxyBridge.GUI.ViewModels;

/// <summary>
/// "Номер для SMS-кода" window on the store page (owner, 13.12): pick Claude or ChatGPT and a US number,
/// pay, then the number and the code show up here. Server side: /api/store/sms/* and product "sms".
/// </summary>
public sealed class SmsViewModel : ViewModelBase
{
    private readonly StoreService _api = StoreService.Instance;
    private readonly Func<Window?> _window;
    private readonly DispatcherTimer _clock;
    private List<SmsServiceInfo> _catalog = new();
    private string _screen = "pick";          // pick | paying | number
    private string _service = "claude";
    private string _type = "sim";
    private string _method = "yookassa";
    private bool _busy;
    private bool _loading;
    private string _token = "";
    private string _payUrl = "";
    private DateTime _payStarted;
    private DateTime _nextPoll;
    private bool _polling;
    private SmsNumberInfo? _number;

    public SmsViewModel(Func<Window?> window)
    {
        _window = window;
        OpenCommand = new RelayCommand(async () => await OpenAsync());
        CloseCommand = new RelayCommand(Close);
        SelectServiceCommand = new RelayCommand<string>(s => { if (s != null && ServiceAvailable(s)) { _service = s; _type = "sim"; FixType(); RaiseAll(); } });
        SelectTypeCommand = new RelayCommand<string>(t => { if (t != null && Type(t)?.Available == true) { _type = t; RaiseAll(); } });
        SetMethodCommand = new RelayCommand<string>(m => { if (m != null) { _method = m; RaiseAll(); } });
        PayCommand = new RelayCommand(async () => await PayAsync());
        OpenPayPageCommand = new RelayCommand(() => OpenUrl(_payUrl));
        CancelNumberCommand = new RelayCommand(async () => await CancelAsync());
        CopyNumberCommand = new RelayCommand(async () => await CopyAsync(_number?.Phone ?? "", "sms.copied_number"));
        CopyCodeCommand = new RelayCommand(async () => await CopyAsync(_number?.Codes.LastOrDefault() ?? "", "sms.copied_code"));
        AnotherCommand = new RelayCommand(async () => { _number = null; _screen = "pick"; Status.Clear(); RaiseAll(); await LoadCatalogAsync(); });

        _clock = new DispatcherTimer { Interval = TimeSpan.FromSeconds(1) };
        _clock.Tick += async (_, _) => await TickAsync();
    }

    public LocStatus Status { get; } = new();

    public ICommand OpenCommand { get; }
    public ICommand CloseCommand { get; }
    public ICommand SelectServiceCommand { get; }
    public ICommand SelectTypeCommand { get; }
    public ICommand SetMethodCommand { get; }
    public ICommand PayCommand { get; }
    public ICommand OpenPayPageCommand { get; }
    public ICommand CancelNumberCommand { get; }
    public ICommand CopyNumberCommand { get; }
    public ICommand CopyCodeCommand { get; }
    public ICommand AnotherCommand { get; }

    // ---------------------------------------------------------------- state for the view

    public bool IsOpen { get; private set; }
    public bool IsPickScreen => _screen == "pick";
    public bool IsPayingScreen => _screen == "paying";
    public bool IsNumberScreen => _screen == "number";
    public bool IsLoading => _loading;
    public bool NotBusy => !_busy;

    public bool IsClaude => _service == "claude";
    public bool IsOpenAI => _service == "openai";
    public bool ClaudeAvailable => ServiceAvailable("claude");
    public bool OpenAIAvailable => ServiceAvailable("openai");
    public bool IsSim => _type == "sim";
    public bool IsVirtual => _type == "virtual";
    public bool SimAvailable => Type("sim")?.Available == true;
    public bool VirtualAvailable => Type("virtual")?.Available == true;
    public string SimPriceText => PriceOf("sim");
    public string VirtualPriceText => PriceOf("virtual");
    public bool IsCard => _method == "yookassa";
    public bool IsCrypto => _method == "cryptobot";
    public bool IsXRocket => _method == "xrocket";

    public string ServiceTitle => Service()?.Title ?? (IsClaude ? "Claude" : "ChatGPT");
    public string TypeTitle => IsSim ? I18n.T("sms.type.sim_short") : I18n.T("sms.type.virtual_short");
    public int? Price => Type(_type) is { Available: true } t ? t.PriceRub : null;
    public string PriceText => Price is int p ? Rub(p) : "--";
    public string PayButtonText => Price is int p ? I18n.T("sms.pay", Rub(p)) : I18n.T("sms.pay_plain");
    public bool CanPay => Price != null && !_busy && !_loading;

    // the bought number
    public bool NumberIsClaude => (_number?.Service ?? _service) == "claude";
    public bool NumberIsOpenAI => !NumberIsClaude;
    public string NumberLine => _number == null ? "" : I18n.T("sms.number_line",
        _number.ServiceTitle, _number.Type == "sim" ? I18n.T("sms.type.sim_short") : I18n.T("sms.type.virtual_short"), Rub(_number.AmountRub));
    public string PhoneText => FormatPhone(_number?.Phone ?? "");
    public bool HasPhone => !string.IsNullOrEmpty(_number?.Phone);
    public bool IsWaitingCode => _number != null && _number.Codes.Count == 0 && _number.Status is "waiting" or "pending";
    public bool HasCode => _number != null && _number.Codes.Count > 0;
    public bool IsClosedWithoutCode => _number != null && _number.Codes.Count == 0 && _number.Status is "canceled" or "expired" or "failed";
    public string CodeText => SpaceCode(_number?.Codes.LastOrDefault() ?? "");
    public string MessageText => string.IsNullOrWhiteSpace(_number?.Message) ? "" : "«" + _number!.Message.Trim() + "»";
    public bool HasMessage => MessageText.Length > 0;
    public string WaitTitle => I18n.T("sms.waiting", _number?.ServiceTitle ?? ServiceTitle);
    public string WaitHint => I18n.T("sms.wait_hint", Rub(_number?.AmountRub ?? 0));
    public string Step2Text => I18n.T("sms.step2", _number?.ServiceTitle ?? ServiceTitle);
    public string CancelText => I18n.T("sms.cancel", Rub(_number?.AmountRub ?? 0));
    public bool CanCancel => _number?.CanCancel == true && !_busy;
    public string RefundAmount => Rub(_number?.AmountRub ?? 0);
    public string RefundText => _number?.Refunded == true ? I18n.T("sms.refund_card") : I18n.T("sms.refund_manual");
    public string TimerText
    {
        get
        {
            if (_number?.ExpiresAt is not { } exp) return "15:00";
            var left = exp - DateTime.UtcNow;
            if (left < TimeSpan.Zero) left = TimeSpan.Zero;
            return $"{(int)left.TotalMinutes:00}:{left.Seconds:00}";
        }
    }
    /// <summary>0..1 of the 15 minutes left, for the ring.</summary>
    public double TimerLeft => _number?.ExpiresAt is { } exp ? Math.Clamp((exp - DateTime.UtcNow).TotalSeconds / 900.0, 0, 1) : 1;
    public string PayingTitle => I18n.T(_payingProcessing ? "sms.paying.processing" : "sms.paying.wait");
    private bool _payingProcessing;

    // ---------------------------------------------------------------- actions

    private async Task OpenAsync()
    {
        IsOpen = true;
        Status.Clear();
        OnPropertyChanged(nameof(IsOpen));
        _clock.Start();
        if (_screen != "paying")
        {
            // a number bought a moment ago (here, on the site or in the bot) comes back on screen
            try
            {
                var live = (await _api.GetSmsNumbersAsync()).FirstOrDefault(n => n.IsLive);
                if (live != null) { _number = live; _screen = "number"; }
                else if (_screen == "number" && _number != null && !_number.IsLive) { _number = null; _screen = "pick"; }
            }
            catch (StoreException) { }
        }
        RaiseAll();
        await LoadCatalogAsync();
    }

    private void Close()
    {
        IsOpen = false;
        OnPropertyChanged(nameof(IsOpen));
        if (_screen != "paying" && !(IsNumberScreen && IsWaitingCode)) _clock.Stop();
    }

    private async Task LoadCatalogAsync()
    {
        _loading = true;
        RaiseAll();
        try
        {
            _catalog = await _api.GetSmsCatalogAsync();
            FixType();
        }
        catch (StoreException ex)
        {
            Status.Set(ex.Code == "network" ? "store.err.network" : "sms.err.catalog", StatusKind.Error);
        }
        finally
        {
            _loading = false;
            RaiseAll();
        }
    }

    private async Task PayAsync()
    {
        if (!CanPay) return;
        _busy = true;
        Status.Set("store.creating", StatusKind.Neutral);
        RaiseAll();
        try
        {
            var (token, url, amount) = await _api.CreateOrderAsync("sms", new JsonObject { ["service"] = _service, ["type"] = _type }, _method);
            _token = token;
            _payUrl = url;
            _payStarted = DateTime.UtcNow;
            _payingProcessing = false;
            _screen = "paying";
            Status.Clear();
            OpenUrl(url);
            _clock.Start();
        }
        catch (StoreException ex)
        {
            Status.Set(ex.Code switch
            {
                "unavailable" => "sms.err.unavailable",
                "out_of_stock" => "sms.err.out_of_stock",
                "network" => "store.err.network",
                _ => "store.err.server"
            }, StatusKind.Error);
        }
        finally
        {
            _busy = false;
            RaiseAll();
        }
    }

    private async Task CancelAsync()
    {
        if (_number == null || !CanCancel) return;
        _busy = true;
        RaiseAll();
        try
        {
            _number = await _api.CancelSmsAsync(_number.Id) ?? _number;
            Status.Clear();
        }
        catch (StoreException ex)
        {
            Status.Set(ex.Code == "too_early" ? "sms.err.too_early" : "sms.err.cannot_cancel", StatusKind.Warning);
        }
        finally
        {
            _busy = false;
            RaiseAll();
        }
    }

    /// <summary>Every second: the timer; every few seconds: the payment, then the code.</summary>
    private async Task TickAsync()
    {
        OnPropertyChanged(nameof(TimerText));
        OnPropertyChanged(nameof(TimerLeft));
        if (_polling || DateTime.UtcNow < _nextPoll) return;
        _polling = true;
        try
        {
            if (_screen == "paying" && _token.Length > 0)
            {
                _nextPoll = DateTime.UtcNow.AddSeconds(3);
                var st = await _api.GetOrderAsync(_token);
                if (st.Sms is { } n && n.Phone.Length > 0)
                {
                    _number = n;
                    _screen = "number";
                    _token = "";
                }
                else if (st.State is "failed" or "canceled")
                {
                    _screen = "pick";
                    _token = "";
                    Status.Set(st.State == "failed" ? "sms.err.failed" : "sms.err.payment_canceled", StatusKind.Error);
                }
                else
                {
                    _payingProcessing = st.State is "processing" or "done";
                    if (DateTime.UtcNow - _payStarted > TimeSpan.FromMinutes(40)) { _screen = "pick"; _token = ""; }
                }
                RaiseAll();
            }
            else if (_screen == "number" && _number != null && (_number.Status is "waiting" or "pending" or "received") && _number.IsLive)
            {
                _nextPoll = DateTime.UtcNow.AddSeconds(4);
                var fresh = (await _api.GetSmsNumbersAsync()).FirstOrDefault(x => x.Id == _number.Id);
                if (fresh != null) { _number = fresh; RaiseAll(); }
            }
            else if (!IsOpen)
            {
                _clock.Stop();
            }
        }
        catch (StoreException)
        {
            _nextPoll = DateTime.UtcNow.AddSeconds(8);
        }
        finally
        {
            _polling = false;
        }
    }

    private async Task CopyAsync(string text, string doneKey)
    {
        if (string.IsNullOrEmpty(text)) return;
        try
        {
            var clipboard = _window()?.Clipboard;
            if (clipboard == null) return;
            await clipboard.SetTextAsync(text);
            Status.Set(doneKey, StatusKind.Success);
        }
        catch (Exception ex)
        {
            AppLog.Warn("sms copy failed: " + ex.GetType().Name);
        }
    }

    // ---------------------------------------------------------------- helpers

    private SmsServiceInfo? Service(string? id = null) => _catalog.FirstOrDefault(s => s.Id == (id ?? _service));
    private SmsTypeInfo? Type(string id) => Service()?.Types.FirstOrDefault(t => t.Id == id);
    private bool ServiceAvailable(string id) => Service(id)?.Types.Any(t => t.Available) == true;
    private string PriceOf(string type) => Type(type) is { Available: true } t ? Rub(t.PriceRub) : I18n.T("sms.none");

    private void FixType()
    {
        if (!ServiceAvailable(_service))
        {
            var other = _catalog.FirstOrDefault(s => s.Types.Any(t => t.Available));
            if (other != null) _service = other.Id;
        }
        if (Type(_type)?.Available != true)
        {
            var t = Service()?.Types.FirstOrDefault(x => x.Available);
            if (t != null) _type = t.Id;
        }
    }

    private static string Rub(int n) => n.ToString("N0", CultureInfo.GetCultureInfo("ru-RU")) + " ₽";

    private static string FormatPhone(string p)
    {
        var m = Regex.Match(p ?? "", @"^\+1(\d{3})(\d{3})(\d{4})$");
        return m.Success ? $"+1 ({m.Groups[1].Value}) {m.Groups[2].Value}-{m.Groups[3].Value}" : p ?? "";
    }

    private static string SpaceCode(string c) => c.Length == 6 && c.All(char.IsDigit) ? c[..3] + " " + c[3..] : c;

    private static void OpenUrl(string? url)
    {
        if (string.IsNullOrWhiteSpace(url)) return;
        try
        {
            System.Diagnostics.Process.Start(new System.Diagnostics.ProcessStartInfo { FileName = url, UseShellExecute = true });
        }
        catch (Exception ex)
        {
            AppLog.Error("Failed to open payment page", ex);
        }
    }

    private void RaiseAll()
    {
        foreach (var name in new[]
        {
            nameof(IsPickScreen), nameof(IsPayingScreen), nameof(IsNumberScreen), nameof(IsLoading), nameof(NotBusy),
            nameof(IsClaude), nameof(IsOpenAI), nameof(ClaudeAvailable), nameof(OpenAIAvailable), nameof(IsSim), nameof(IsVirtual),
            nameof(SimAvailable), nameof(VirtualAvailable), nameof(SimPriceText), nameof(VirtualPriceText), nameof(IsCard),
            nameof(IsCrypto), nameof(IsXRocket), nameof(ServiceTitle), nameof(TypeTitle), nameof(Price), nameof(PriceText),
            nameof(PayButtonText), nameof(CanPay), nameof(NumberIsClaude), nameof(NumberIsOpenAI), nameof(NumberLine),
            nameof(PhoneText), nameof(HasPhone), nameof(IsWaitingCode), nameof(HasCode), nameof(IsClosedWithoutCode),
            nameof(CodeText), nameof(MessageText), nameof(HasMessage), nameof(WaitTitle), nameof(WaitHint), nameof(Step2Text),
            nameof(CancelText), nameof(CanCancel), nameof(RefundAmount), nameof(RefundText), nameof(TimerText), nameof(TimerLeft),
            nameof(PayingTitle)
        })
            OnPropertyChanged(name);
    }
}
