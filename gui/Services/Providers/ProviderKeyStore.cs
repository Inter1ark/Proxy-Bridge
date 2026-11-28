using System;
using System.Runtime.InteropServices;
using System.Text;

namespace ProxyBridge.GUI.Services.Providers;

/// <summary>
/// Provider API keys in config.json. On Windows the key is encrypted with DPAPI for the current user
/// ("dpapi:" prefix), so a copied config file does not give the key away; elsewhere it is kept as
/// base64 ("b64:"), readable only by the user like the rest of the config.
/// </summary>
public static class ProviderKeyStore
{
    public static string Get(string provider)
    {
        var config = ConfigManager.LoadConfig();
        return config.ProviderKeys.TryGetValue(provider, out var stored) ? Unprotect(stored) : "";
    }

    public static void Set(string provider, string key)
    {
        var config = ConfigManager.LoadConfig();
        if (string.IsNullOrWhiteSpace(key)) config.ProviderKeys.Remove(provider);
        else config.ProviderKeys[provider] = Protect(key.Trim());
        ConfigManager.SaveConfig(config);
    }

    private static string Protect(string key)
    {
        var bytes = Encoding.UTF8.GetBytes(key);
        if (OperatingSystem.IsWindows())
        {
            try
            {
                return "dpapi:" + Convert.ToBase64String(Dpapi(bytes, protect: true));
            }
            catch (Exception ex)
            {
                AppLog.Warn("provider key: DPAPI failed, stored without it: " + ex.Message);
            }
        }
        return "b64:" + Convert.ToBase64String(bytes);
    }

    private static string Unprotect(string stored)
    {
        try
        {
            if (stored.StartsWith("dpapi:", StringComparison.Ordinal) && OperatingSystem.IsWindows())
                return Encoding.UTF8.GetString(Dpapi(Convert.FromBase64String(stored[6..]), protect: false));
            if (stored.StartsWith("b64:", StringComparison.Ordinal))
                return Encoding.UTF8.GetString(Convert.FromBase64String(stored[4..]));
        }
        catch (Exception ex)
        {
            AppLog.Warn("provider key: cannot read the saved key: " + ex.Message);
        }
        return "";
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct DataBlob
    {
        public int Size;
        public IntPtr Data;
    }

    [DllImport("crypt32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
    private static extern bool CryptProtectData(ref DataBlob dataIn, string? description, IntPtr entropy,
        IntPtr reserved, IntPtr prompt, int flags, ref DataBlob dataOut);

    [DllImport("crypt32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
    private static extern bool CryptUnprotectData(ref DataBlob dataIn, IntPtr description, IntPtr entropy,
        IntPtr reserved, IntPtr prompt, int flags, ref DataBlob dataOut);

    [DllImport("kernel32.dll")]
    private static extern IntPtr LocalFree(IntPtr mem);

    private const int UiForbidden = 0x1;

    private static byte[] Dpapi(byte[] input, bool protect)
    {
        var inBlob = new DataBlob { Size = input.Length, Data = Marshal.AllocHGlobal(Math.Max(1, input.Length)) };
        var outBlob = new DataBlob();
        try
        {
            Marshal.Copy(input, 0, inBlob.Data, input.Length);
            var ok = protect
                ? CryptProtectData(ref inBlob, "ProxyBridge provider key", IntPtr.Zero, IntPtr.Zero, IntPtr.Zero, UiForbidden, ref outBlob)
                : CryptUnprotectData(ref inBlob, IntPtr.Zero, IntPtr.Zero, IntPtr.Zero, IntPtr.Zero, UiForbidden, ref outBlob);
            if (!ok) throw new InvalidOperationException("DPAPI error " + Marshal.GetLastWin32Error());
            var result = new byte[outBlob.Size];
            Marshal.Copy(outBlob.Data, result, 0, outBlob.Size);
            return result;
        }
        finally
        {
            Marshal.FreeHGlobal(inBlob.Data);
            if (outBlob.Data != IntPtr.Zero) LocalFree(outBlob.Data);
        }
    }
}
