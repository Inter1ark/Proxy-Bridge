using Avalonia.Controls;
using Avalonia.Markup.Xaml;

namespace ProxyBridge.GUI.Views;

/// <summary>The "Номер для SMS-кода" window over the main window (view model: SmsViewModel).</summary>
public partial class SmsOverlay : UserControl
{
    public SmsOverlay()
    {
        InitializeComponent();
    }

    private void InitializeComponent() => AvaloniaXamlLoader.Load(this);
}
