using Avalonia;
using Avalonia.Threading;
using ProxyBridge.GUI.Services;
using System;
using System.Threading;
using System.Threading.Tasks;

namespace ProxyBridge.GUI;

class Program
{
    private static Mutex? _instanceMutex;
    private static EventWaitHandle? _showEvent;

    [STAThread]
    public static void Main(string[] args)
    {
        // One copy per Windows user: a second start shows the window of the running one and quits
        // (a client had two copies fighting over the same proxy rules). Test runs with their own
        // config folder (PROXYBRIDGE_CONFIG_DIR) are left alone.
        if (OperatingSystem.IsWindows() && string.IsNullOrEmpty(Environment.GetEnvironmentVariable("PROXYBRIDGE_CONFIG_DIR")) && !BecomeSingleInstance())
            return;

        // Unhandled errors go to the support log (Settings, "Open logs folder").
        AppDomain.CurrentDomain.UnhandledException += (s, e) =>
        {
            Console.Error.WriteLine($"UNHANDLED: {e.ExceptionObject}");
            AppLog.Error($"UNHANDLED: {e.ExceptionObject}");
        };

        TaskScheduler.UnobservedTaskException += (s, e) =>
        {
            AppLog.Error($"TASK UNOBSERVED: {e.Exception}");
            e.SetObserved(); // Prevent crash
        };

        try
        {
            BuildAvaloniaApp()
                .StartWithClassicDesktopLifetime(args);
        }
        catch (Exception ex)
        {
            Console.Error.WriteLine($"FATAL: {ex}");
            AppLog.Error($"FATAL: {ex}");
        }
    }

    private static bool BecomeSingleInstance()
    {
        try
        {
            var name = @"Local\ProxyBridge-GUI-" + Environment.UserName;
            _instanceMutex = new Mutex(true, name, out var created);
            _showEvent = new EventWaitHandle(false, EventResetMode.AutoReset, name + "-show");
            if (!created)
            {
                _showEvent.Set();
                return false;
            }
            var listener = new Thread(() =>
            {
                while (_showEvent.WaitOne())
                    Dispatcher.UIThread.Post(() => (Application.Current as App)?.BringToFront());
            }) { IsBackground = true, Name = "single-instance" };
            listener.Start();
        }
        catch (Exception ex)
        {
            // never block the start because of this
            AppLog.Warn("Single instance check failed: " + ex.GetType().Name);
        }
        return true;
    }

    public static AppBuilder BuildAvaloniaApp()
    {
        var builder = AppBuilder.Configure<App>().UsePlatformDetect();
        if (OperatingSystem.IsMacOS())
            builder = builder.With(new AvaloniaNativePlatformOptions { RenderingMode = MacRenderingModes() });
        return builder.WithInterFont().LogToTrace();
    }

    /// <summary>
    /// macOS renderer order. Metal leaked a window-sized surface per rendered frame (tens of GB
    /// after a couple of hours), so OpenGL comes first and software is the fallback.
    /// PB_MAC_RENDER=metal|opengl|software overrides it for diagnostics.
    /// </summary>
    private static AvaloniaNativeRenderingMode[] MacRenderingModes()
    {
        switch ((Environment.GetEnvironmentVariable("PB_MAC_RENDER") ?? "").Trim().ToLowerInvariant())
        {
            case "metal": return new[] { AvaloniaNativeRenderingMode.Metal, AvaloniaNativeRenderingMode.Software };
            case "software": return new[] { AvaloniaNativeRenderingMode.Software };
            default: return new[] { AvaloniaNativeRenderingMode.OpenGl, AvaloniaNativeRenderingMode.Software };
        }
    }
}
