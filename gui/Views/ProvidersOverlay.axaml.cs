using Avalonia.Controls;
using Avalonia.Input;
using Avalonia.Markup.Xaml;
using ProxyBridge.GUI.ViewModels;

namespace ProxyBridge.GUI.Views;

public partial class ProvidersOverlay : UserControl
{
    public ProvidersOverlay()
    {
        InitializeComponent();
    }

    private void InitializeComponent() => AvaloniaXamlLoader.Load(this);

    /// <summary>Enter in the key field connects.</summary>
    private void OnKeyBoxKeyDown(object? sender, KeyEventArgs e)
    {
        if (e.Key != Key.Enter || DataContext is not MainWindowViewModel vm) return;
        e.Handled = true;
        if (vm.Providers.ConnectCommand.CanExecute(null)) vm.Providers.ConnectCommand.Execute(null);
    }
}
