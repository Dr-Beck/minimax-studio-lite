using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Security.Cryptography;
using Microsoft.Win32;

internal static partial class Installer {
    const string CompatibleManifest = "manifest-cu128.json";
    static bool compatibleBase;
    internal static long CompatibleBytes { get; private set; }

    // Windows reports e.g. 32.0.15.7680 for NVIDIA 576.80 and 32.0.16.2147
    // for 621.47. Read version resources only. Never load a CUDA DLL into setup.
    internal static int DriverBranch(string version) {
        Version v;
        if (!Version.TryParse(version, out v)) return 0;
        if (v.Build < 0) return v.Major >= 300 && v.Major <= 999 ? v.Major : 0;
        if (v.Build < 13 || v.Build > 19 || v.Revision < 0 || v.Revision > 9999) return 0;
        return (v.Build % 10) * 100 + v.Revision / 100;
    }

    static int LocalDriverBranch() {
        if (!String.IsNullOrEmpty(Environment.GetEnvironmentVariable("MINIMAX_QA_WORK"))) {
            string test = Environment.GetEnvironmentVariable("MINIMAX_QA_DRIVER");
            if (test != null) return DriverBranch(test);
        }
        try {
            var v = FileVersionInfo.GetVersionInfo(Path.Combine(Environment.SystemDirectory, "nvcuda.dll"));
            int branch = DriverBranch(v.FileVersion);
            if (branch != 0) return branch;
        } catch (Exception) { }
        // Some laptop drivers expose the CUDA DLL only via the driver store.
        try {
            using (var display = Registry.LocalMachine.OpenSubKey(
                @"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}")) {
                if (display == null) return 0;
                int newest = 0;
                foreach (string name in display.GetSubKeyNames()) {
                    int index;
                    if (!Int32.TryParse(name, out index)) continue;
                    using (var device = display.OpenSubKey(name)) {
                        if (device == null) continue;
                        string provider = device.GetValue("ProviderName") as string;
                        string hardware = device.GetValue("MatchingDeviceId") as string;
                        if (!(provider ?? "").StartsWith("NVIDIA", StringComparison.OrdinalIgnoreCase) &&
                            !(hardware ?? "").StartsWith(@"pci\ven_10de", StringComparison.OrdinalIgnoreCase)) continue;
                        newest = Math.Max(newest, DriverBranch(device.GetValue("DriverVersion") as string));
                    }
                }
                return newest;
            }
        } catch (Exception) { return 0; }
    }

    // Both manifests and their file hashes are inside the installer. The choice
    // is fixed before looking up a resume bookmark, even for offline installs.
    static void SelectBase(ref string location, ref string hash) {
        var assembly = Assembly.GetExecutingAssembly();
        using (var stream = assembly.GetManifestResourceStream(CompatibleManifest)) {
            if (stream == null) return;
            int branch = LocalDriverBranch();
            if (branch == 0 || branch >= 580) return;
            using (var sha = SHA256.Create())
                hash = BitConverter.ToString(sha.ComputeHash(stream)).Replace("-", "").ToLowerInvariant();
            stream.Position = 0;
            long bytes = 0;
            foreach (var raw in (System.Collections.IEnumerable)ReadObject(stream)["parts"])
                bytes = checked(bytes + Convert.ToInt64(((Dictionary<string,object>)raw)["bytes"]));
            CompatibleBytes = bytes;
            location = new Uri(new Uri(location, UriKind.Absolute), CompatibleManifest).AbsoluteUri;
            compatibleBase = true;
        }
    }

    static string PartFile(int index) {
        return (compatibleBase ? "lite-cu128" : "lite") + ".zip.part" + index.ToString("D4", System.Globalization.CultureInfo.InvariantCulture);
    }

    static string WizardFor(string root) {
        // Repair must follow the installed inventory even after a driver change.
        if (!File.Exists(Path.Combine(root, @"MiniMaxRuntime\studio-cu128-base.json"))) return "wizard.zip";
        if (Array.IndexOf(Assembly.GetExecutingAssembly().GetManifestResourceNames(), "wizard-cu128.zip") < 0)
            throw new IOException(LabelFor("Скачайте актуальный установщик Studio для обновления этой копии.",
                                           "Download the latest Studio installer to update this copy."));
        return "wizard-cu128.zip";
    }
}
