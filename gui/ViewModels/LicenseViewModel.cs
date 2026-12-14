using System;
using System.Diagnostics;
using System.Threading.Tasks;
using System.Windows.Input;
using ProxyBridge.GUI.Services;

namespace ProxyBridge.GUI.ViewModels;

public class LicenseViewModel : ViewModelBase
{
    private readonly LicenseService _license;
    private readonly bool _autoVerify;

    private string _keyText = "";
    private string _emailText = "";
    private bool _isBusy;
    private bool _isTrialMode;

    /// <summary>Raised on the UI thread after a successful activation / verification.</summary>
    public event Action? Activated;

    public LicenseViewModel() : this(LicenseService.Instance, false, null) { }

    /// <param name="initialMessageKey">Optional i18n key shown as an error on open (for example "license.msg.unlinked").</param>
    public LicenseViewModel(LicenseService license, bool autoVerify, string? initialMessageKey)
    {
        _license = license;
        _autoVerify = autoVerify;

        var cached = _license.GetCachedState();
        if (cached.HasKey) _keyText = cached.Key;
        else
        {
            // the key that ended stays in the field: after renewing on the site the user just presses Activate
            var ended = _license.GetExpiredKey();
            if (!string.IsNullOrWhiteSpace(ended)) { _keyText = ended; _isRenewVisible = true; }
        }

        if (!string.IsNullOrWhiteSpace(initialMessageKey))
            Status.Set(initialMessageKey, initialMessageKey == "license.msg.unlinked" ? StatusKind.Neutral : StatusKind.Error);
        if (initialMessageKey == "license.err.expired") _isRenewVisible = true;

        ActivateCommand = new RelayCommand(async () => await ActivateAsync(), () => !_isBusy);
        StartTrialCommand = new RelayCommand(async () => await StartTrialAsync(), () => !_isBusy);
        ShowTrialCommand = new RelayCommand(() => { IsTrialMode = true; Status.Clear(); });
        ShowKeyCommand = new RelayCommand(() => { IsTrialMode = false; Status.Clear(); });
        BuyCommand = new RelayCommand(OpenBuyPage);
        RenewCommand = new RelayCommand(OpenRenewPage);
        AddDeviceCommand = new RelayCommand(OpenAddDevicePage);
        SetRussianCommand = new RelayCommand(() => I18n.Instance.SetLanguageAndSave(I18n.Russian));
        SetEnglishCommand = new RelayCommand(() => I18n.Instance.SetLanguageAndSave(I18n.English));

        I18n.Instance.LanguageChanged += OnLanguageChanged;
    }

    /// <summary>Status line under the key field (re-localized on language change).</summary>
    public LocStatus Status { get; } = new();

    public string KeyText
    {
        get => _keyText;
        set => SetProperty(ref _keyText, (value ?? "").ToUpperInvariant());
    }

    public bool IsBusy
    {
        get => _isBusy;
        set
        {
            if (SetProperty(ref _isBusy, value))
            {
                OnPropertyChanged(nameof(IsNotBusy));
                (ActivateCommand as RelayCommand)?.RaiseCanExecuteChanged();
                (StartTrialCommand as RelayCommand)?.RaiseCanExecuteChanged();
            }
        }
    }

    public bool IsNotBusy => !_isBusy;

    public string EmailText
    {
        get => _emailText;
        set => SetProperty(ref _emailText, value ?? "");
    }

    /// <summary>The window asks for an email and starts a free trial day instead of taking a key.</summary>
    public bool IsTrialMode
    {
        get => _isTrialMode;
        set
        {
            if (SetProperty(ref _isTrialMode, value))
            {
                OnPropertyChanged(nameof(IsKeyMode));
                OnPropertyChanged(nameof(IsTrialOfferVisible));
            }
        }
    }

    public bool IsKeyMode => !_isTrialMode;

    /// <summary>"Try one day free" under the key field: not for a key that ended or ran out of devices.</summary>
    public bool IsTrialOfferVisible => !_isTrialMode && !_isRenewVisible && !_isAddDeviceVisible;

    public ICommand StartTrialCommand { get; }
    public ICommand ShowTrialCommand { get; }
    public ICommand ShowKeyCommand { get; }

    private bool _isRenewVisible;

    /// <summary>The key has ended: show "Renew this key" (opens the site with the key filled in).</summary>
    public bool IsRenewVisible
    {
        get => _isRenewVisible;
        set { if (SetProperty(ref _isRenewVisible, value)) OnPropertyChanged(nameof(IsTrialOfferVisible)); }
    }

    public ICommand RenewCommand { get; }

    private bool _isAddDeviceVisible;
    /// <summary>The key is used on every device it covers: offer to add one more slot on the site.</summary>
    public bool IsAddDeviceVisible
    {
        get => _isAddDeviceVisible;
        set { if (SetProperty(ref _isAddDeviceVisible, value)) OnPropertyChanged(nameof(IsTrialOfferVisible)); }
    }

    public ICommand AddDeviceCommand { get; }

    public bool IsRussian => I18n.Instance.IsRussian;
    public bool IsEnglish => !I18n.Instance.IsRussian;

    public ICommand ActivateCommand { get; }
    public ICommand BuyCommand { get; }
    public ICommand SetRussianCommand { get; }
    public ICommand SetEnglishCommand { get; }

    private void OnLanguageChanged()
    {
        Status.Refresh();
        OnPropertyChanged(nameof(IsRussian));
        OnPropertyChanged(nameof(IsEnglish));
    }

    public void Detach()
    {
        I18n.Instance.LanguageChanged -= OnLanguageChanged;
    }

    /// <summary>Called by the window once it is opened: runs the online verification for a stale cache.</summary>
    public async Task OnOpenedAsync()
    {
        if (!_autoVerify) return;

        IsBusy = true;
        Status.Set("license.msg.verifying");
        try
        {
            var result = await _license.VerifyForStartupAsync();
            if (result.Ok)
            {
                Status.Set("license.msg.verified", StatusKind.Success);
                Activated?.Invoke();
                return;
            }

            Status.Set(LicenseService.ErrorToKey(result.Error), StatusKind.Error, result.Error);
            IsRenewVisible = result.Error == "expired";
            IsAddDeviceVisible = result.Error == "device_limit";
            if (IsRenewVisible && string.IsNullOrWhiteSpace(KeyText)) KeyText = _license.GetExpiredKey();
        }
        catch (Exception ex)
        {
            Debug.WriteLine($"[License] verify failed: {ex.Message}");
            Status.Set(LicenseService.ErrorToKey("network"), StatusKind.Error);
        }
        finally
        {
            IsBusy = false;
        }
    }

    private async Task ActivateAsync()
    {
        if (IsBusy) return;

        var key = LicenseService.NormalizeKey(KeyText);
        if (!LicenseService.IsValidKeyFormat(key))
        {
            Status.Set("license.msg.bad_format", StatusKind.Error);
            return;
        }
        KeyText = key;

        IsBusy = true;
        Status.Set("license.msg.activating");
        try
        {
            var result = await _license.ActivateAsync(key);
            if (result.Ok)
            {
                var plan = LicenseService.PlanToDisplayName(result.Plan);
                if (string.IsNullOrEmpty(plan))
                    Status.Set("license.msg.activated", StatusKind.Success);
                else
                    Status.Set("license.msg.activated_plan", StatusKind.Success, plan);
                Activated?.Invoke();
                return;
            }

            Status.Set(LicenseService.ErrorToKey(result.Error), StatusKind.Error, result.Error);
            IsRenewVisible = result.Error == "expired";
            IsAddDeviceVisible = result.Error == "device_limit";
        }
        catch (Exception ex)
        {
            Debug.WriteLine($"[License] activate failed: {ex.Message}");
            Status.Set(LicenseService.ErrorToKey("network"), StatusKind.Error);
        }
        finally
        {
            IsBusy = false;
        }
    }

    private async Task StartTrialAsync()
    {
        if (IsBusy) return;
        var email = (EmailText ?? "").Trim();
        var at = email.IndexOf('@');
        if (at < 1 || email.LastIndexOf('.') < at + 2 || email.EndsWith('.') || email.Contains(' '))
        {
            Status.Set("license.err.bad_email", StatusKind.Error);
            return;
        }
        EmailText = email;

        IsBusy = true;
        Status.Set("license.msg.trial_starting");
        try
        {
            var (result, key) = await _license.StartTrialAsync(email);
            if (result.Ok)
            {
                KeyText = key;
                Status.Set("license.msg.trial_started", StatusKind.Success);
                Activated?.Invoke();
                return;
            }
            Status.Set(LicenseService.ErrorToKey(result.Error), StatusKind.Error, result.Error);
        }
        catch (Exception ex)
        {
            Debug.WriteLine($"[License] trial failed: {ex.Message}");
            Status.Set(LicenseService.ErrorToKey("network"), StatusKind.Error);
        }
        finally
        {
            IsBusy = false;
        }
    }

    private void OpenAddDevicePage()
    {
        var key = LicenseService.NormalizeKey(KeyText);
        if (!LicenseService.IsValidKeyFormat(key)) return;
        Status.Set("license.msg.add_device_hint", StatusKind.Neutral);
        try
        {
            Process.Start(new ProcessStartInfo { FileName = LicenseService.AddDevicesUrl(key), UseShellExecute = true });
        }
        catch
        {
            // browser could not be opened
        }
    }

    private void OpenRenewPage()
    {
        var key = LicenseService.NormalizeKey(KeyText);
        if (!LicenseService.IsValidKeyFormat(key)) key = _license.GetExpiredKey();
        Status.Set("license.msg.renew_hint", StatusKind.Neutral);
        try
        {
            Process.Start(new ProcessStartInfo
            {
                FileName = string.IsNullOrWhiteSpace(key) ? LicenseService.BuyUrl : LicenseService.RenewUrl(key),
                UseShellExecute = true
            });
        }
        catch
        {
            // browser could not be opened
        }
    }

    private static void OpenBuyPage()
    {
        try
        {
            Process.Start(new ProcessStartInfo
            {
                FileName = LicenseService.BuyUrl,
                UseShellExecute = true
            });
        }
        catch
        {
            // browser could not be opened
        }
    }
}
