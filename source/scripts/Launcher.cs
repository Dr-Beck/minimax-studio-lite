using System;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Win32;
using System.Collections.Generic;
using System.Management;
using System.Runtime.InteropServices;
using System.Web.Script.Serialization;

internal static class Launcher
{
    private static string QuoteArgument(string value)
    {
        var result = new StringBuilder("\"");
        int slashes = 0;
        foreach (char c in value)
        {
            if (c == '\\') { slashes++; continue; }
            result.Append('\\', c == '"' ? slashes * 2 + 1 : slashes);
            result.Append(c);
            slashes = 0;
        }
        result.Append('\\', slashes * 2);
        return result.Append('"').ToString();
    }

    [STAThread]
    private static void Main(string[] args)
    {
        if (args.Length == 3 && args[0] == "--update-window")
        {
            Application.EnableVisualStyles();
            UpdateWindow.Run(args[1], args[2]);
            return;
        }
        string root = AppDomain.CurrentDomain.BaseDirectory.TrimEnd(Path.DirectorySeparatorChar);
        Process backend = null;
        bool spawned = false;
        try
        {
            // Local developer routing is not included in public distributions.
            string redirectFile = Path.Combine(root, "runtime", "publisher-resources.json");
            if (File.Exists(redirectFile))
            {
                var redirect = new JavaScriptSerializer().Deserialize<Dictionary<string, object>>(File.ReadAllText(redirectFile, Encoding.UTF8));
                if (redirect.ContainsKey("daily_launch") && Convert.ToBoolean(redirect["daily_launch"]))
                {
                    string daily = Path.GetFullPath(Path.Combine(root, Convert.ToString(redirect["resource_root"])));
                    string executable = Path.Combine(daily, "MiniMax Studio.exe");
                    if (String.Equals(root, daily.TrimEnd(Path.DirectorySeparatorChar), StringComparison.OrdinalIgnoreCase)
                        || !File.Exists(executable) || File.Exists(Path.Combine(daily, "runtime", "publisher-resources.json")))
                        throw new Exception("Проверьте путь к рабочей Full в runtime/publisher-resources.json.");
                    var forward = new ProcessStartInfo(executable, String.Join(" ", Array.ConvertAll(args, QuoteArgument)));
                    forward.WorkingDirectory = daily;
                    forward.UseShellExecute = false;
                    forward.CreateNoWindow = true;
                    using (var child = Process.Start(forward)) { child.WaitForExit(); Environment.ExitCode = child.ExitCode; }
                    return;
                }
            }
            if (Array.IndexOf(args, "--unregister") >= 0) { RegisterApplication(root, false); return; }
            string openPath = null;
            int openIndex = Array.IndexOf(args, "--open");
            if (openIndex >= 0 && openIndex + 1 < args.Length) openPath = Path.GetFullPath(args[openIndex + 1]);
            else if (args.Length == 1 && File.Exists(args[0])) openPath = Path.GetFullPath(args[0]);
            if (openPath != null && !File.Exists(openPath)) throw new Exception("Исходное видео не найдено: " + openPath);
            string python = Path.Combine(root, "runtime", "python", "pythonw.exe");
            if (!File.Exists(python) || !File.Exists(Path.Combine(root, "app.py")))
                throw new Exception("Keep MiniMax Studio.exe inside its project folder. Portable Python or app.py is missing.");
#if QA_UPDATER
            if (Array.IndexOf(args, "--qa-update-test") < 0) RegisterApplication(root, true);
#else
            if (!IsSupervisedQaRoot(root)) RegisterApplication(root, true);
#endif
            if (Array.IndexOf(args, "--register") >= 0) return;
            string expected;
            using (SHA256 hash = SHA256.Create())
                expected = BitConverter.ToString(hash.ComputeHash(Encoding.UTF8.GetBytes(root.ToLowerInvariant()))).Replace("-", "").ToLowerInvariant();
            int port = -1, firstFree = -1;
            bool ready = false;
            for (int candidate = 8190; candidate < 8200; candidate++)
            {
                if (PortFree(candidate)) { if (firstFree < 0) firstFree = candidate; continue; }
                string status = ReadStatus(candidate);
                if (status != null && status.Contains(expected)) { ready = true; port = candidate; break; }
            }
            string connectionPath = Path.Combine(root,"runtime","agent-connection.json");
            if (!ready && File.Exists(connectionPath))
            {
                try
                {
                    var connection = new JavaScriptSerializer().Deserialize<Dictionary<string,object>>(File.ReadAllText(connectionPath,Encoding.UTF8));
                    int candidate = new Uri((string)connection["url"]).Port;
                    string status = ReadStatus(candidate);
                    if (status != null && status.Contains(expected)) { ready=true; port=candidate; }
                }
                catch (Exception) { /* A stale receipt is optional; launch on a free port. */ }
            }
            if (!ready)
            {
                CheckStartupUpdate(root, args, python);
                if (TryStartPendingUpdate(root, args)) return;
                if (Array.IndexOf(args, "--auto-update-health") < 0 && !File.Exists(Path.Combine(root, "runtime", "auto-update", "ready.json")) &&
                    !File.Exists(Path.Combine(root, "runtime", "auto-update", "transaction.json"))) CleanupUpdateRunners(root);
            }
            if (!ready) port = firstFree;
            if (!ready && port < 0)
            {
                var listener=new System.Net.Sockets.TcpListener(IPAddress.Loopback,0);
                listener.Start();port=((IPEndPoint)listener.LocalEndpoint).Port;listener.Stop();
            }
            if (!ready)
            {
                string temporary = Path.Combine(root, "runtime", "tmp");
                Directory.CreateDirectory(temporary);
                ProcessStartInfo start = new ProcessStartInfo(python, "-B \"" + Path.Combine(root, "app.py") + "\" --desktop --owner-pid " + Process.GetCurrentProcess().Id + " --port " + port);
                start.WorkingDirectory = root;
                start.UseShellExecute = false;
                start.CreateNoWindow = true;
                start.EnvironmentVariables["TEMP"] = temporary;
                start.EnvironmentVariables["TMP"] = temporary;
                start.EnvironmentVariables["PYTHONDONTWRITEBYTECODE"] = "1";
                Process process = Process.Start(start);
                backend = process;
                spawned = true;
                int startupAttempts = File.Exists(Path.Combine(root, "runtime", "data-cleanup-request.json")) ? 1500 : 100;
                for (int i = 0; i < startupAttempts; i++)
                {
                    if (process.HasExited)
                    {
                        string cleanupError = Path.Combine(root, "runtime", "data-cleanup-error.txt");
                        throw new Exception(File.Exists(cleanupError) ? File.ReadAllText(cleanupError, Encoding.UTF8) : "Studio server could not start. Check runtime/logs/server.log.");
                    }
                    string status = ReadStatus(port);
                    if (status != null && status.Contains(expected)) { ready = true; break; }
                    Thread.Sleep(200);
                }
                if (!ready) throw new Exception("Studio is taking longer to start. Reopen the launcher shortly; existing jobs are preserved.");
            }
            bool attachedAgent = false;
            if (backend == null)
            {
                var status = new JavaScriptSerializer().Deserialize<Dictionary<string, object>>(ReadStatus(port));
                if (!status.ContainsKey("process_id")) throw new Exception("Не удалось подтвердить сервер этой Studio.");
                backend = Process.GetProcessById(Convert.ToInt32(status["process_id"]));
                attachedAgent = VerifyExistingBackend(status, expected, backend.MainModule.FileName, root);
            }
            // Retain an actual process handle, not a PID that Windows can reuse.
            IntPtr backendHandle = backend.Handle;
            if (Array.IndexOf(args, "--check-startup") >= 0)
            {
                Directory.CreateDirectory(Path.Combine(root, "runtime", "logs"));
                File.WriteAllText(Path.Combine(root, "runtime", "logs", "launcher-check.json"), new JavaScriptSerializer().Serialize(new { port = port, root_hash = expected, ready = true, open_path = openPath, page = openPath == null ? "" : "/clip-editor.html?open=" + Uri.EscapeDataString(openPath) }));
#if QA_UPDATER
                int qaHealth = Array.IndexOf(args, "--auto-update-health");
                Guid qaNonce;
                if (Array.IndexOf(args, "--qa-update-test") >= 0 && qaHealth >= 0 && qaHealth + 1 < args.Length && Guid.TryParseExact(args[qaHealth + 1], "N", out qaNonce))
                {
                    string path = Path.Combine(root, "runtime", "auto-update", "health-" + qaNonce.ToString("N") + ".json");
                    File.WriteAllText(path + ".tmp", new JavaScriptSerializer().Serialize(new { nonce = qaNonce.ToString("N"), version = File.ReadAllText(Path.Combine(root, "VERSION"), Encoding.UTF8).Trim() }), Encoding.UTF8);
                    File.Move(path + ".tmp", path);
                }
#endif
                return;
            }
            string edge = FindBrowser();
            if (edge == null) throw new Exception("Не найден доступный Chrome или Edge. Откройте http://127.0.0.1:" + port + " в своём браузере. Системные блокировки браузеров студия не изменяет.");
            string profile = Path.Combine(root, "runtime", Path.GetFileName(edge).Equals("chrome.exe", StringComparison.OrdinalIgnoreCase) ? "chrome-profile" : "browser-profile");
            Directory.CreateDirectory(profile);
            string page = openPath == null ? "" : "/clip-editor.html?open=" + Uri.EscapeDataString(openPath);
            ProcessStartInfo browser = new ProcessStartInfo(edge, "--app=http://127.0.0.1:" + port + page + " --user-data-dir=\"" + profile + "\" --disk-cache-dir=\"" + Path.Combine(root, "runtime", "browser-cache") + "\" --no-first-run --no-default-browser-check --disable-background-networking --disable-component-update --disable-background-mode");
            browser.UseShellExecute = false;
            browser.WorkingDirectory = root;
            browser.EnvironmentVariables["TEMP"] = Path.Combine(root, "runtime", "tmp");
            browser.EnvironmentVariables["TMP"] = Path.Combine(root, "runtime", "tmp");
            Process.Start(browser);
            Directory.CreateDirectory(Path.Combine(root, "runtime", "logs"));
            File.AppendAllText(Path.Combine(root, "runtime", "logs", "launcher.log"), DateTime.Now.ToString("s") + " Browser launch requested: " + edge + " on " + port + Environment.NewLine);
            HashSet<int> browserPids = null;
            Stopwatch opening = Stopwatch.StartNew();
            while (!backend.HasExited && opening.ElapsedMilliseconds < 30000)
            {
                browserPids = ProfileProcesses(edge, profile);
                if (HasStudioWindow(browserPids)) break;
                Thread.Sleep(100);
            }
            if (browserPids == null || !HasStudioWindow(browserPids))
                throw new Exception("Окно Studio не открылось. Фоновый сервер этой попытки будет закрыт.");
            var placement = new WindowMemory(root);
            var mainWindows = StudioWindows(browserPids);
            if (mainWindows.Count == 1) placement.Attach(mainWindows[0]);
            int updateHealth = Array.IndexOf(args, "--auto-update-health");
            if (updateHealth >= 0 && updateHealth + 1 < args.Length)
            {
                Guid healthNonce;
                if (Guid.TryParseExact(args[updateHealth + 1], "N", out healthNonce))
                {
                    string verifiedVersion = File.ReadAllText(Path.Combine(root,"VERSION"),Encoding.UTF8).Trim();
                    if (!WaitForHealth(port,backend,expected,verifiedVersion))
                        throw new Exception("Сервер новой версии не подтвердил готовность.");
                    string updateDir = Path.Combine(root, "runtime", "auto-update");
                    Directory.CreateDirectory(updateDir);
                    string healthPath = Path.Combine(updateDir, "health-" + healthNonce.ToString("N") + ".json");
                    string version = File.ReadAllText(Path.Combine(root, "VERSION"), Encoding.UTF8).Trim();
                    string stagedHealth = healthPath + ".tmp";
                    File.WriteAllText(stagedHealth, new JavaScriptSerializer().Serialize(new { nonce = healthNonce.ToString("N"), version = version }), Encoding.UTF8);
                    File.Move(stagedHealth, healthPath);
                }
            }
            string cleanupSignal = Path.Combine(root, "runtime", "data-cleanup-now.json");
            string updateFolder = Path.Combine(root, "runtime", "auto-update");
            string restartFile = Path.Combine(updateFolder, "restart-" + Process.GetCurrentProcess().Id + ".json");
            DateTime restartUntil = DateTime.MinValue;
            int ticks = 0;
            while (!backend.HasExited && HasStudioWindow(browserPids) && (attachedAgent || !File.Exists(cleanupSignal)))
            {
                placement.Sample();
                if (spawned && ticks++ % 5 == 0 && File.Exists(restartFile))
                {
                    try
                    {
                        var json = new JavaScriptSerializer();
                        var request = json.Deserialize<Dictionary<string,object>>(File.ReadAllText(restartFile));
                        File.Delete(restartFile);
                        string readyFile = Path.Combine(updateFolder, "ready.json");
                        var readyUpdate = json.Deserialize<Dictionary<string,object>>(File.ReadAllText(readyFile));
                        if (Convert.ToInt32(request["backend"]) == backend.Id &&
                            (string)request["version"] == (string)readyUpdate["version"] &&
                            Math.Abs((DateTime.UtcNow - new DateTime(1970,1,1)).TotalSeconds - Convert.ToDouble(request["time"])) < 10)
                        {
                            var windows = StudioWindows(browserPids);
                            string reason = windows.Count != 1 ? "windows" :
                                (PostMessage(windows[0], 0x0010, IntPtr.Zero, IntPtr.Zero) ? "closing" : "failed");
                            if (reason == "closing") restartUntil = DateTime.UtcNow.AddMinutes(2);
                            File.WriteAllText(restartFile + ".reply", reason, Encoding.ASCII);
                        }
                    }
                    catch (Exception ex) { Trace.WriteLine(ex.Message); }
                }
                Thread.Sleep(50);
            }
            placement.Flush();
            if (!attachedAgent && File.Exists(cleanupSignal))
            {
                using (var progress = new CleanupProgress())
                {
                    progress.Show();
                    Application.DoEvents();
                    CleanConfirmedData(root, backend, edge, profile, python, true, progress);
                }
                MessageBox.Show("Данные Studio удалены. Настройки и модели сохранены.", "MiniMax Studio", MessageBoxButtons.OK, MessageBoxIcon.Information);
            }
            else if (spawned && DateTime.UtcNow < restartUntil)
            {
                // WM_CLOSE respects the browser's unsaved-work dialog. Only
                // hand over after the last owned Studio window actually exits.
                if (!backend.HasExited) StopBackend(root, backend);
                backend.WaitForExit(15000);
                spawned = false;
                CheckStartupUpdate(root, new string[0], python);
                if (!TryStartPendingUpdate(root, new string[0]))
                    Process.Start(new ProcessStartInfo(Path.Combine(root,"MiniMax Studio.exe"), "--skip-auto-update") { WorkingDirectory=root, UseShellExecute=false });
                return;
            }
            else if (ShouldStopAfterWindow(attachedAgent, backend.HasExited)) StopBackend(root, backend);
        }
        catch (Exception error)
        {
            if (spawned) StopBackend(root, backend);
            Directory.CreateDirectory(Path.Combine(root, "runtime", "logs"));
            File.AppendAllText(Path.Combine(root, "runtime", "logs", "launcher.log"), DateTime.Now.ToString("s") + " " + error.ToString() + Environment.NewLine);
            if (Array.IndexOf(args, "--check-startup") < 0) MessageBox.Show(error.Message, "MiniMax Studio", MessageBoxButtons.OK, MessageBoxIcon.Warning);
            else Environment.ExitCode = 1;
        }
        finally
        {
            if (spawned) StopBackend(root, backend);
        }
    }

    private static void RegisterApplication(string root, bool install)
    {
        string executable = Path.Combine(root, "MiniMax Studio.exe");
        string command = "\"" + executable + "\" --open \"%1\"";
        string[] extensions = { ".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v" };
        string shortcutPath = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Programs), "MiniMax Studio.lnk");
        if (!install)
        {
            using (RegistryKey owner = Registry.CurrentUser.OpenSubKey("Software\\Classes\\Applications\\MiniMax Studio.exe\\shell\\open\\command"))
                if (owner == null || !String.Equals(owner.GetValue("") as string, command, StringComparison.OrdinalIgnoreCase)) return;
            if (File.Exists(shortcutPath)) File.Delete(shortcutPath);
            foreach (string ext in extensions)
                Registry.CurrentUser.DeleteSubKeyTree("Software\\Classes\\SystemFileAssociations\\" + ext + "\\shell\\MiniMaxStudio", false);
            Registry.CurrentUser.DeleteSubKeyTree("Software\\Classes\\Applications\\MiniMax Studio.exe", false);
            Registry.CurrentUser.DeleteSubKeyTree("Software\\Classes\\MiniMaxStudio.Video", false);
            Registry.CurrentUser.DeleteSubKeyTree("Software\\MiniMaxStudio\\Capabilities", false);
            using (RegistryKey key = Registry.CurrentUser.OpenSubKey("Software\\RegisteredApplications", true))
                if (key != null) key.DeleteValue("MiniMax Studio", false);
            return;
        }
        using (RegistryKey app = Registry.CurrentUser.CreateSubKey("Software\\Classes\\Applications\\MiniMax Studio.exe"))
        {
            app.SetValue("FriendlyAppName", "MiniMax Studio");
            using (RegistryKey cmd = app.CreateSubKey("shell\\open\\command")) cmd.SetValue("", command);
            using (RegistryKey types = app.CreateSubKey("SupportedTypes")) foreach (string ext in extensions) types.SetValue(ext, "");
        }
        using (RegistryKey cmd = Registry.CurrentUser.CreateSubKey("Software\\Classes\\MiniMaxStudio.Video\\shell\\open\\command")) cmd.SetValue("", command);
        using (RegistryKey capabilities = Registry.CurrentUser.CreateSubKey("Software\\MiniMaxStudio\\Capabilities"))
        {
            capabilities.SetValue("ApplicationName", "MiniMax Studio");
            capabilities.SetValue("ApplicationDescription", "АИ-видеоредактор: правка выбранного фрагмента без копирования исходника");
            using (RegistryKey types = capabilities.CreateSubKey("FileAssociations")) foreach (string ext in extensions) types.SetValue(ext, "MiniMaxStudio.Video");
        }
        using (RegistryKey apps = Registry.CurrentUser.CreateSubKey("Software\\RegisteredApplications")) apps.SetValue("MiniMax Studio", "Software\\MiniMaxStudio\\Capabilities");
        foreach (string ext in extensions)
            using (RegistryKey verb = Registry.CurrentUser.CreateSubKey("Software\\Classes\\SystemFileAssociations\\" + ext + "\\shell\\MiniMaxStudio"))
            {
                verb.SetValue("", "Открыть в MiniMax Studio"); verb.SetValue("Icon", executable);
                using (RegistryKey cmd = verb.CreateSubKey("command")) cmd.SetValue("", command);
            }
        object shell = null, shortcut = null;
        try
        {
            shell = Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));
            shortcut = shell.GetType().InvokeMember("CreateShortcut", System.Reflection.BindingFlags.InvokeMethod, null, shell, new object[] { shortcutPath });
            shortcut.GetType().InvokeMember("TargetPath", System.Reflection.BindingFlags.SetProperty, null, shortcut, new object[] { executable });
            shortcut.GetType().InvokeMember("WorkingDirectory", System.Reflection.BindingFlags.SetProperty, null, shortcut, new object[] { root });
            shortcut.GetType().InvokeMember("Save", System.Reflection.BindingFlags.InvokeMethod, null, shortcut, null);
        }
        finally
        {
            if (shortcut != null) Marshal.FinalReleaseComObject(shortcut);
            if (shell != null) Marshal.FinalReleaseComObject(shell);
        }
        SHChangeNotify(0x08000000, 0, IntPtr.Zero, IntPtr.Zero);
    }

    [DllImport("shell32.dll")]
    private static extern void SHChangeNotify(uint eventId, uint flags, IntPtr item1, IntPtr item2);

    private static bool IsSupervisedQaRoot(string root)
    {
        string work = Environment.GetEnvironmentVariable("MINIMAX_QA_WORK");
        if (String.IsNullOrEmpty(work)) return false;
        try
        {
            string prefix = Path.GetFullPath(work).TrimEnd(Path.DirectorySeparatorChar) + Path.DirectorySeparatorChar;
            return Path.GetFullPath(root).StartsWith(prefix, StringComparison.OrdinalIgnoreCase);
        }
        catch (Exception) { return false; }
    }

    // The launcher must exit before its own EXE can be replaced. A separate
    // copy keeps the same progress window across the handoff to the installer.
    private static string displayFolder;
    private static Process displayProcess;

    private static void BeginDisplay(string root)
    {
        if (displayProcess != null && !displayProcess.HasExited) return;
        string parent = Path.Combine(root,"runtime","auto-update");
        Directory.CreateDirectory(parent);
        foreach (var old in Directory.GetDirectories(parent,"display-*"))
        {
            try {
                Guid id;
                if (!Guid.TryParseExact(Path.GetFileName(old).Substring(8),"N",out id) ||
                    (File.GetAttributes(old) & FileAttributes.ReparsePoint)!=0 ||
                    !File.Exists(Path.Combine(old,"done"))) continue;
                foreach (string file in new[]{"StudioUpdate.exe","status.json","status.cancel","done"})
                    File.Delete(Path.Combine(old,file));
                Directory.Delete(old,false);
            } catch (Exception) { }
        }
        displayFolder = Path.Combine(parent,"display-"+Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(displayFolder);
        string copy = Path.Combine(displayFolder,"StudioUpdate.exe");
        File.Copy(Path.Combine(root,"MiniMax Studio.exe"),copy);
        displayProcess = Process.Start(new ProcessStartInfo(copy,"--update-window "+QuoteArgument(root)+" "+QuoteArgument(displayFolder)) {
            UseShellExecute=false, WorkingDirectory=displayFolder
        });
    }

    private static void EndDisplay()
    {
        try { if (displayFolder!=null) File.WriteAllText(Path.Combine(displayFolder,"done"),""); }
        catch (Exception) { }
        displayFolder=null; displayProcess=null;
    }

    private static void CheckStartupUpdate(string root, string[] args, string python)
    {
        string folder = Path.Combine(root,"runtime","auto-update");
        if (Array.IndexOf(args,"--skip-auto-update")>=0 || Array.IndexOf(args,"--auto-update-health")>=0 ||
            Array.IndexOf(args,"--check-startup")>=0 || (!String.IsNullOrEmpty(Environment.GetEnvironmentVariable("MINIMAX_QA_WORK")) &&
            Environment.GetEnvironmentVariable("MINIMAX_QA_CHECK_UPDATES")!="1") ||
            Directory.Exists(Path.Combine(root,".git")) || !File.Exists(Path.Combine(root,"BUILD.json")) ||
            File.Exists(Path.Combine(folder,"transaction.json"))) return;
        try
        {
            BeginDisplay(root);
            string progress=Path.Combine(displayFolder,"status.json");
            var start=new ProcessStartInfo(python,"-B -m studio.update_startup "+QuoteArgument(root)+" "+QuoteArgument(progress));
            start.UseShellExecute=false; start.CreateNoWindow=true; start.WorkingDirectory=root;
            using (Process probe=Process.Start(start))
            {
                while (!probe.WaitForExit(120))
                {
                    if (!File.Exists(Path.Combine(displayFolder,"status.cancel"))) continue;
                    if (!probe.WaitForExit(1700)) { probe.Kill(); probe.WaitForExit(); }
                    break;
                }
            }
        }
        catch (Exception ex) { Trace.WriteLine(ex.Message); }
    }

    private static void CleanupUpdateRunners(string root)
    {
        string parent = Path.GetFullPath(Path.Combine(root, "runtime", "auto-update"));
        if (!Directory.Exists(parent)) return;
        foreach (string directory in Directory.GetDirectories(parent, "runner-*"))
        {
            try
            {
                string path = Path.GetFullPath(directory), name = Path.GetFileName(path);
                Guid value;
                if (!String.Equals(Path.GetDirectoryName(path), parent, StringComparison.OrdinalIgnoreCase) ||
                    !name.StartsWith("runner-", StringComparison.Ordinal) || !Guid.TryParseExact(name.Substring(7), "N", out value) ||
                    (File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0) continue;
                string ownerPath = Path.Combine(path, "owner.pid");
                int owner;
                if (File.Exists(ownerPath) && Int32.TryParse(File.ReadAllText(ownerPath), out owner))
                {
                    try
                    {
                        Process active = Process.GetProcessById(owner);
                        if (!active.HasExited && String.Equals(active.MainModule.FileName, Path.Combine(path, "pythonw.exe"), StringComparison.OrdinalIgnoreCase)) continue;
                    }
                    catch (ArgumentException) { }
                    catch (System.ComponentModel.Win32Exception) { continue; }
                }
                Directory.Delete(path, true); // A live runner remains locked and is skipped.
            }
            catch (IOException) { }
            catch (UnauthorizedAccessException) { }
        }
    }

    private static bool TryStartPendingUpdate(string root, string[] args)
    {
        bool handedOff=false;
        try {
            handedOff=StartPendingUpdate(root,args);
            return handedOff;
        }
        finally { if (!handedOff) EndDisplay(); }
    }

    private static bool StartPendingUpdate(string root, string[] args)
    {
        bool checkOnly = Array.IndexOf(args, "--check-startup") >= 0;
#if QA_UPDATER
        if (Array.IndexOf(args, "--qa-update-test") >= 0 && !String.IsNullOrEmpty(Environment.GetEnvironmentVariable("MINIMAX_QA_WORK"))) checkOnly = false;
#endif
        if (Array.IndexOf(args, "--skip-auto-update") >= 0 || Array.IndexOf(args, "--auto-update-health") >= 0 ||
            checkOnly || Array.IndexOf(args, "--register") >= 0) return false;
        string updateDir = Path.Combine(root, "runtime", "auto-update");
        if (!File.Exists(Path.Combine(updateDir, "ready.json")) && !File.Exists(Path.Combine(updateDir, "transaction.json"))) return false;
        try
        {
            string settings = Path.Combine(root, "data", "auto-update.json");
            if (File.Exists(settings) && !File.Exists(Path.Combine(updateDir, "transaction.json")))
            {
                var config = new JavaScriptSerializer().Deserialize<Dictionary<string, object>>(File.ReadAllText(settings, Encoding.UTF8));
                if (config.ContainsKey("enabled") && !Convert.ToBoolean(config["enabled"])) return false;
            }
            string nonce = Guid.NewGuid().ToString("N");
            string transactionPath = Path.Combine(updateDir, "transaction.json");
            string runner;
            if (File.Exists(transactionPath))
            {
                var transaction = new JavaScriptSerializer().Deserialize<Dictionary<string, object>>(File.ReadAllText(transactionPath, Encoding.UTF8));
                string recorded = transaction.ContainsKey("runner") ? transaction["runner"] as string : null;
                string name = recorded == null ? "" : Path.GetFileName(recorded.Replace('/', Path.DirectorySeparatorChar));
                Guid runnerId;
                if (recorded != "runtime/auto-update/" + name || !name.StartsWith("runner-", StringComparison.Ordinal) ||
                    !Guid.TryParseExact(name.Substring(7), "N", out runnerId))
                    throw new Exception("Невозможно безопасно восстановить незавершённое обновление. Резервная копия сохранена.");
                runner = Path.Combine(updateDir, name);
                if (!File.Exists(Path.Combine(runner, "pythonw.exe")) || !File.Exists(Path.Combine(runner, "studio", "update_apply_helper.py")) ||
                    (File.GetAttributes(runner) & FileAttributes.ReparsePoint) != 0)
                    throw new Exception("Не найден помощник восстановления. Резервная копия сохранена.");
            }
            else
            {
                runner = Path.Combine(updateDir, "runner-" + nonce);
                Directory.CreateDirectory(runner);
                foreach (string file in Directory.GetFiles(Path.Combine(root, "runtime", "python")))
                    File.Copy(file, Path.Combine(runner, Path.GetFileName(file)), false);
                foreach (string path in Directory.GetFiles(runner, "python*._pth"))
                    File.WriteAllText(path, Path.GetFileNameWithoutExtension(path) + ".zip\n.\n", Encoding.ASCII);
                string studio = Path.Combine(runner, "studio"); Directory.CreateDirectory(studio);
                File.WriteAllText(Path.Combine(studio, "__init__.py"), "", Encoding.ASCII);
                foreach (string name in new[] { "update_apply_helper.py", "update_download.py", "update_trust.py", "patch_installer.py" })
                    File.Copy(Path.Combine(root, "studio", name), Path.Combine(studio, name), false);
            }
            var arguments = new List<string> { "-B", "-m", "studio.update_apply_helper", root, Process.GetCurrentProcess().Id.ToString(), nonce };
            arguments.AddRange(args);
            var start = new ProcessStartInfo(Path.Combine(runner, "pythonw.exe"), String.Join(" ", arguments.ConvertAll(QuoteArgument).ToArray()));
            start.UseShellExecute = false; start.CreateNoWindow = true; start.WorkingDirectory = runner;
            try {
                BeginDisplay(root);
                start.EnvironmentVariables["MINIMAX_UPDATE_DISPLAY"]=displayFolder;
                start.EnvironmentVariables["MINIMAX_UPDATE_DISPLAY_PID"]=displayProcess.Id.ToString();
            } catch (Exception ex) { Trace.WriteLine(ex.Message); }
            Process helper = Process.Start(start);
            File.WriteAllText(Path.Combine(runner, "owner.pid"), helper.Id.ToString(), Encoding.ASCII);
            string ready = Path.Combine(updateDir, "helper-ready-" + nonce);
            Stopwatch wait = Stopwatch.StartNew();
            while (wait.ElapsedMilliseconds < 5000 && !helper.HasExited)
            {
                if (File.Exists(ready)) return true;
                Thread.Sleep(50);
            }
            File.WriteAllText(Path.Combine(updateDir, "helper-cancel-" + nonce), "cancel", Encoding.ASCII);
        }
        catch (Exception)
        {
            if (File.Exists(Path.Combine(updateDir, "transaction.json")))
                throw new Exception("Восстановление обновления не запустилось. Резервная копия и проекты сохранены.");
            /* A failed helper must never prevent ordinary startup. */
        }
        return false;
    }

    internal static void Supervise(Func<bool> hasWindows, Func<bool> backendExited, Action stop)
    {
        // Native HWND lifetime: reload/navigation/minimize never close the server.
        while (!backendExited() && hasWindows()) Thread.Sleep(50);
        if (!backendExited()) stop();
    }

    internal static bool ShouldStopAfterWindow(bool attachedAgent, bool backendExited)
    {
        return !attachedAgent && !backendExited;
    }

    internal static bool VerifyExistingBackend(Dictionary<string, object> status, string expected, string executable, string root)
    {
        if (!status.ContainsKey("root_hash") || !String.Equals(status["root_hash"] as string, expected, StringComparison.OrdinalIgnoreCase))
            throw new Exception("Не удалось подтвердить сервер этой Studio.");
        bool desktop = status.ContainsKey("desktop_mode") && status["desktop_mode"] is bool && (bool)status["desktop_mode"];
        bool agent = !desktop && status.ContainsKey("agent_mode") && status["agent_mode"] is bool && (bool)status["agent_mode"];
        if (!desktop && !agent)
            throw new Exception("Сервер Studio запущен отдельно или использует старую версию. Закройте его и откройте MiniMax Studio.exe заново.");
        string folder = Path.Combine(root, "runtime", "python");
        bool ownPython = String.Equals(executable, Path.Combine(folder, "pythonw.exe"), StringComparison.OrdinalIgnoreCase) ||
            (agent && String.Equals(executable, Path.Combine(folder, "python.exe"), StringComparison.OrdinalIgnoreCase));
        if (!ownPython) throw new Exception("Не удалось подтвердить процесс этой Studio.");
        return agent;
    }

    internal static void StopBackend(string root, Process backend)
    {
        if (backend == null) return;
        try
        {
            if (backend.HasExited) return;
            try { File.WriteAllText(Path.Combine(root, "runtime", "desktop-closed.txt"), backend.Id.ToString()); }
            catch (IOException) { } // Disk errors must not leave GPU processes alive.
            // Its Windows job object immediately kills writer, renderer and media children.
            backend.Kill();
        }
        catch (InvalidOperationException) { }
    }

    internal static void CleanConfirmedData(string root, Process backend, string browser, string profile, string python, bool browserStarted = true, CleanupProgress progress = null)
    {
        if (!File.Exists(Path.Combine(root, "runtime", "data-cleanup-now.json")) ||
            !File.Exists(Path.Combine(root, "runtime", "data-cleanup-request.json")))
            throw new Exception("Нет подтверждённой заявки на очистку.");
        StopBackend(root, backend);
        if (!backend.WaitForExit(5000))
            throw new Exception("Сервер Studio ещё работает. Очистка не началась.");
        // Both executable and --user-data-dir must match this Studio exactly.
        for (int attempt = 0; browserStarted && attempt < 50; attempt++)
        {
            var owned = ProfileProcesses(browser, profile, true);
            if (owned.Count == 0) break;
            foreach (int pid in owned)
            {
                try { using (Process process = Process.GetProcessById(pid)) { if (!process.HasExited) process.Kill(); process.WaitForExit(100); } }
                catch (ArgumentException) { }
                catch (InvalidOperationException) { }
            }
            Thread.Sleep(100);
        }
        if (browserStarted && ProfileProcesses(browser, profile, true).Count != 0)
            throw new Exception("Окна Studio ещё работают. Очистка не началась.");
        ProcessStartInfo clean = new ProcessStartInfo(python, "-B \"" + Path.Combine(root, "app.py") + "\" --cleanup-now");
        clean.WorkingDirectory = root;
        clean.UseShellExecute = false;
        clean.CreateNoWindow = true;
        using (Process worker = Process.Start(clean))
        {
            var cleanupDeadline=DateTime.UtcNow.AddMinutes(10);
            while (!worker.WaitForExit(150))
            {
                if (DateTime.UtcNow >= cleanupDeadline)
                {
                    worker.Kill();
                    throw new Exception("Очистка остановлена по таймауту. Следующий запуск Studio откроет программу; оставшиеся данные сохранены.");
                }
                if (progress != null)
                {
                    progress.UpdateFrom(Path.Combine(root, "runtime", "data-cleanup-progress.json"));
                    Application.DoEvents();
                }
            }
            if (worker.ExitCode != 0)
            {
                string error = Path.Combine(root, "runtime", "data-cleanup-error.txt");
                throw new Exception(File.Exists(error) ? File.ReadAllText(error, Encoding.UTF8) : "Очистка не завершена. Заявка сохранена.");
            }
            if (progress != null)
            {
                progress.UpdateFrom(Path.Combine(root, "runtime", "data-cleanup-progress.json"));
                Application.DoEvents();
                Thread.Sleep(400);
            }
        }
        if (File.Exists(Path.Combine(root, "runtime", "data-cleanup-now.json")) ||
            File.Exists(Path.Combine(root, "runtime", "data-cleanup-request.json")) ||
            !File.Exists(Path.Combine(root, "runtime", "data-cleanup-result.json")))
            throw new Exception("Очистка не подтверждена. Заявка сохранена.");
    }

    internal sealed class CleanupProgress : Form
    {
        private readonly Label label = new Label();
        private readonly ProgressBar bar = new ProgressBar();
        internal CleanupProgress()
        {
            Text = "Удаление данных Studio"; Width = 440; Height = 145;
            FormBorderStyle = FormBorderStyle.FixedDialog; ControlBox = false;
            StartPosition = FormStartPosition.CenterScreen;
            label.SetBounds(20, 18, 390, 25); label.Text = "Подготовка к удалению…";
            bar.SetBounds(20, 52, 385, 24); bar.Style = ProgressBarStyle.Marquee;
            Controls.Add(label); Controls.Add(bar);
        }
        internal void UpdateFrom(string path)
        {
            try
            {
                var data = new JavaScriptSerializer().Deserialize<Dictionary<string, object>>(File.ReadAllText(path, Encoding.UTF8));
                int total = Convert.ToInt32(data["total"]), completed = Convert.ToInt32(data["completed"]);
                string stage = Convert.ToString(data["stage"]);
                if (total <= 0 && stage != "Готово") { label.Text = stage + "…"; bar.Style = ProgressBarStyle.Marquee; return; }
                int percent = total == 0 ? 100 : Math.Max(0, Math.Min(100, completed * 100 / total));
                bar.Style = ProgressBarStyle.Continuous; bar.Value = percent;
                label.Text = stage + " · " + percent + "% папок";
            }
            catch (IOException) { }
            catch (ArgumentException) { }
        }
    }

    private static HashSet<int> ProfileProcesses(string browser, string profile, bool includeChildren = false)
    {
        var pids = new HashSet<int>();
        using (var search = new ManagementObjectSearcher("SELECT ProcessId,ExecutablePath,CommandLine FROM Win32_Process WHERE Name='" + Path.GetFileName(browser) + "'"))
        using (var rows = search.Get())
        {
            foreach (ManagementObject row in rows)
            {
                if (!String.Equals(Convert.ToString(row["ExecutablePath"]), browser, StringComparison.OrdinalIgnoreCase)) continue;
                string command = Convert.ToString(row["CommandLine"]);
                if (String.IsNullOrEmpty(command)) continue;
                int count;
                IntPtr argv = CommandLineToArgvW(command, out count);
                if (argv == IntPtr.Zero) continue;
                try
                {
                    bool matching = false, child = false;
                    for (int i = 0; i < count; i++)
                    {
                        string arg = Marshal.PtrToStringUni(Marshal.ReadIntPtr(argv, i * IntPtr.Size));
                        if (arg.StartsWith("--type=")) child = true;
                        if (arg.StartsWith("--user-data-dir=")) matching = String.Equals(Path.GetFullPath(arg.Substring(16)).TrimEnd('\\'), Path.GetFullPath(profile).TrimEnd('\\'), StringComparison.OrdinalIgnoreCase);
                    }
                    if (matching && (includeChildren || !child)) pids.Add(Convert.ToInt32(row["ProcessId"]));
                }
                finally { LocalFree(argv); }
            }
        }
        return pids;
    }

    // Chrome keys app windows by URL, but Studio can use a different port
    // on every launch. Keep the placement with this installation instead.
    [StructLayout(LayoutKind.Sequential)]
    internal struct Placement
    {
        public int length, flags, show, minX, minY, maxX, maxY, left, top, right, bottom;
    }
    [DllImport("user32.dll")] private static extern bool GetWindowPlacement(IntPtr hwnd, ref Placement placement);
    [DllImport("user32.dll")] private static extern bool SetWindowPlacement(IntPtr hwnd, ref Placement placement);
    internal sealed class WindowMemory
    {
        private readonly string path;
        private IntPtr handle;
        private string pending, written;
        private DateTime changed;
        internal WindowMemory(string root)
        {
            path = Path.Combine(root, "data", "private", "window-placement.json");
        }
        private static System.Drawing.Rectangle Work(Screen s)
        {
            // WINDOWPLACEMENT stores workspace coordinates (taskbar excluded).
            return new System.Drawing.Rectangle(s.Bounds.Location, s.WorkingArea.Size);
        }
        internal static System.Drawing.Rectangle Fit(System.Drawing.Rectangle rect, System.Drawing.Rectangle work)
        {
            int w = Math.Min(work.Width, Math.Max(640,rect.Width));
            int h = Math.Min(work.Height, Math.Max(420,rect.Height));
            return new System.Drawing.Rectangle(Math.Max(work.Left,Math.Min(rect.Left,work.Right-w)),
                Math.Max(work.Top,Math.Min(rect.Top,work.Bottom-h)),w,h);
        }
        internal void Attach(IntPtr window)
        {
            try
            {
                handle=window;
                Placement p=new Placement();p.length=Marshal.SizeOf(typeof(Placement));
                if(!GetWindowPlacement(window,ref p))return;
                var screen=Screen.FromHandle(window);
                var area=Work(screen);
                var rect=new System.Drawing.Rectangle(area.Left+area.Width/20,area.Top+area.Height/20,
                    area.Width*9/10,area.Height*9/10);
                bool maximized=true;
                try
                {
                    var json=new JavaScriptSerializer().Deserialize<Dictionary<string,object>>(File.ReadAllText(path));
                    var saved=new System.Drawing.Rectangle(Convert.ToInt32(json["x"]),Convert.ToInt32(json["y"]),
                        Convert.ToInt32(json["width"]),Convert.ToInt32(json["height"]));
                    if(saved.Width>=320 && saved.Height>=200)
                    {
                        rect=saved;maximized=Convert.ToBoolean(json["maximized"]);
                        int best=0;
                        foreach(var candidate in Screen.AllScreens)
                        {
                            var overlap=System.Drawing.Rectangle.Intersect(saved,Work(candidate));
                            if(overlap.Width*overlap.Height>best)
                            {best=overlap.Width*overlap.Height;area=Work(candidate);}
                        }
                        if(best==0)rect.Location=area.Location;
                    }
                }
                catch(Exception ex){Trace.WriteLine(ex.Message);}
                rect=Fit(rect,area);
                p.left=rect.Left;p.top=rect.Top;p.right=rect.Right;p.bottom=rect.Bottom;
                p.flags=0;p.show=maximized?3:1;
                SetWindowPlacement(window,ref p);
                Sample();
            }
            catch(Exception ex){Trace.WriteLine(ex.Message);}
        }
        private Placement prior;
        internal void Sample()
        {
            try
            {
                Placement p=new Placement();p.length=Marshal.SizeOf(typeof(Placement));
                if(!GetWindowPlacement(handle,ref p) || (p.show!=1 && p.show!=3) ||
                    p.right-p.left<320 || p.bottom-p.top<200)return;
                if(p.show!=prior.show || p.left!=prior.left || p.top!=prior.top ||
                   p.right!=prior.right || p.bottom!=prior.bottom)
                {
                    prior=p;
                    pending=new JavaScriptSerializer().Serialize(new {x=p.left,y=p.top,
                        width=p.right-p.left,height=p.bottom-p.top,maximized=p.show==3});
                    changed=DateTime.UtcNow;
                }
                if((DateTime.UtcNow-changed).TotalMilliseconds>=300)Flush();
            }
            catch(Exception ex){Trace.WriteLine(ex.Message);}
        }
        internal void Flush()
        {
            if(pending==null || written==pending)return;
            try
            {
                Directory.CreateDirectory(Path.GetDirectoryName(path));
                string temp=path+"."+Process.GetCurrentProcess().Id+".tmp";
                File.WriteAllText(temp,pending,Encoding.UTF8);
                if(File.Exists(path))File.Replace(temp,path,null);else File.Move(temp,path);
                written=pending;
            }
            catch(Exception ex){Trace.WriteLine(ex.Message);}
        }
    }

    internal static bool HasStudioWindow(HashSet<int> pids)
    {
        bool found = false;
        EnumWindows((window, parameter) => {
            uint pid; GetWindowThreadProcessId(window, out pid);
            if (!pids.Contains((int)pid) || !IsWindowVisible(window) || GetWindow(window, 4) != IntPtr.Zero) return true;
            var name = new StringBuilder(128); GetClassName(window, name, name.Capacity);
            if (name.ToString() == "Chrome_WidgetWin_1") { found = true; return false; }
            return true;
        }, IntPtr.Zero);
        return found;
    }

    [DllImport("user32.dll", EntryPoint="PostMessageW")]
    private static extern bool PostMessage(IntPtr window, uint message, IntPtr wParam, IntPtr lParam);

    private static List<IntPtr> StudioWindows(HashSet<int> pids)
    {
        var windows = new List<IntPtr>();
        EnumWindows((window, parameter) => {
            uint pid; GetWindowThreadProcessId(window, out pid);
            if (!pids.Contains((int)pid) || !IsWindowVisible(window) || GetWindow(window, 4) != IntPtr.Zero) return true;
            var name = new StringBuilder(128); GetClassName(window, name, name.Capacity);
            if (name.ToString() == "Chrome_WidgetWin_1") windows.Add(window);
            return true;
        }, IntPtr.Zero);
        return windows;
    }

    private delegate bool EnumWindowsProc(IntPtr window, IntPtr parameter);
    [DllImport("user32.dll")] private static extern bool EnumWindows(EnumWindowsProc callback, IntPtr parameter);
    [DllImport("user32.dll")] private static extern uint GetWindowThreadProcessId(IntPtr window, out uint pid);
    [DllImport("user32.dll")] private static extern bool IsWindowVisible(IntPtr window);
    [DllImport("user32.dll")] private static extern IntPtr GetWindow(IntPtr window, uint command);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)] private static extern int GetClassName(IntPtr window, StringBuilder name, int max);
    [DllImport("shell32.dll", CharSet=CharSet.Unicode)] private static extern IntPtr CommandLineToArgvW(string command, out int count);
    [DllImport("kernel32.dll")] private static extern IntPtr LocalFree(IntPtr memory);

    private static bool WaitForHealth(int port, Process backend, string expected, string version)
    {
        // The first page loads GPU and model inventory concurrently. One busy
        // request must not roll back an otherwise healthy installation.
        var clock=Stopwatch.StartNew();
        while (clock.ElapsedMilliseconds<30000 && !backend.HasExited)
        {
            try {
                string raw=ReadStatus(port);
                if (raw!=null) {
                    var current=new JavaScriptSerializer().Deserialize<Dictionary<string,object>>(raw);
                    if ((string)current["root_hash"]!=expected || Convert.ToInt32(current["process_id"])!=backend.Id) return false;
                    if ((string)current["version"]==version) return true;
                }
            } catch (Exception ex) { Trace.WriteLine(ex.Message); }
            Thread.Sleep(180);
        }
        return false;
    }

    private static string ReadStatus(int port)
    {
        return ReadEndpoint(port,"/api/desktop-health",1200) ?? ReadEndpoint(port,"/api/status",3500);
    }

    private static string ReadEndpoint(int port,string route,int timeout)
    {
        try
        {
            HttpWebRequest request = (HttpWebRequest)WebRequest.Create("http://127.0.0.1:" + port + route);
            request.Timeout = timeout;
            request.ReadWriteTimeout = timeout;
            request.Proxy = null;
            using (WebResponse response = request.GetResponse())
            using (StreamReader reader = new StreamReader(response.GetResponseStream(), Encoding.UTF8)) return reader.ReadToEnd();
        }
        catch (WebException) { return null; }
    }

    private static string FindBrowser()
    {
        string[] locations = {
            Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), "Google", "Chrome", "Application", "chrome.exe"),
            Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFilesX86), "Google", "Chrome", "Application", "chrome.exe"),
            Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Google", "Chrome", "Application", "chrome.exe"),
            Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFilesX86), "Microsoft", "Edge", "Application", "msedge.exe"),
            Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), "Microsoft", "Edge", "Application", "msedge.exe")
        };
        foreach (string candidate in locations)
        {
            if (!File.Exists(candidate)) continue;
            bool blocked = false;
            foreach (RegistryView view in new [] { RegistryView.Registry64, RegistryView.Registry32 })
            {
                using (RegistryKey hive = RegistryKey.OpenBaseKey(RegistryHive.LocalMachine, view))
                using (RegistryKey key = hive.OpenSubKey(@"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Image File Execution Options\" + Path.GetFileName(candidate)))
                    if (key != null && !String.IsNullOrWhiteSpace(Convert.ToString(key.GetValue("Debugger")))) blocked = true;
            }
            if (!blocked) return candidate;
        }
        return null;
    }

    private static bool PortFree(int port)
    {
        System.Net.Sockets.TcpListener listener = new System.Net.Sockets.TcpListener(IPAddress.Loopback, port);
        try { listener.Start(); return true; }
        catch (System.Net.Sockets.SocketException) { return false; }
        finally { listener.Stop(); }
    }
}
