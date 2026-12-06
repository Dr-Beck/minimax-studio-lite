using System;
using System.Collections.Generic;
using System.IO;
using System.IO.Compression;
using System.Net;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using System.Runtime.InteropServices;
using System.Threading;

[assembly: AssemblyTitle("MiniMax Studio Lite Setup")]
[assembly: AssemblyDescription("Windows installer for the independent MiniMax Studio Lite project")]
[assembly: AssemblyProduct("MiniMax Studio Lite")]
[assembly: AssemblyVersion("1.164.1.0")]
[assembly: AssemblyFileVersion("1.164.1.0")]

internal static class Installer {
    static string LabelFor(string ru, string en) {
        return System.Globalization.CultureInfo.CurrentUICulture.TwoLetterISOLanguageName == "ru" ? ru : en;
    }

    [ComImport, Guid("D57C7288-D4AD-4768-BE02-9D969532D960"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IFileOpenDialog {
        [PreserveSig] int Show(IntPtr owner);
        void SetFileTypes(uint count, IntPtr specs); void SetFileTypeIndex(uint index); void GetFileTypeIndex(out uint index);
        void Advise(IntPtr events, out uint cookie); void Unadvise(uint cookie); void SetOptions(uint options); void GetOptions(out uint options);
        void SetDefaultFolder(IShellItem item); void SetFolder(IShellItem item); void GetFolder(out IShellItem item);
        void GetCurrentSelection(out IShellItem item); void SetFileName([MarshalAs(UnmanagedType.LPWStr)] string name);
        void GetFileName(out IntPtr name); void SetTitle([MarshalAs(UnmanagedType.LPWStr)] string title);
        void SetOkButtonLabel([MarshalAs(UnmanagedType.LPWStr)] string text); void SetFileNameLabel([MarshalAs(UnmanagedType.LPWStr)] string text);
        void GetResult(out IShellItem item); void AddPlace(IShellItem item, int alignment); void SetDefaultExtension([MarshalAs(UnmanagedType.LPWStr)] string extension);
        void Close(int hr); void SetClientGuid(ref Guid guid); void ClearClientData(); void SetFilter(IntPtr filter);
        void GetResults(out IntPtr items); void GetSelectedItems(out IntPtr items);
    }
    [ComImport, Guid("43826D1E-E718-42EE-BC55-A1E261C37BFE"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IShellItem {
        void BindToHandler(IntPtr context, ref Guid handler, ref Guid iid, out IntPtr result);
        void GetParent(out IShellItem parent); void GetDisplayName(uint kind, out IntPtr name);
        void GetAttributes(uint mask, out uint attributes); void Compare(IShellItem other, uint hint, out int order);
    }
    [DllImport("shell32.dll", PreserveSig = false)]
    static extern void SHGetKnownFolderItem(ref Guid folder, uint flags, IntPtr token, ref Guid iid, out IShellItem item);
    static string ChooseParent(IntPtr owner) {
        var dialog = (IFileOpenDialog)Activator.CreateInstance(Type.GetTypeFromCLSID(new Guid("DC1C5A9C-E88A-4DDE-A5A1-60F82A20AEF7")));
        IShellItem computer = null, result = null;
        try {
            uint options; dialog.GetOptions(out options); dialog.SetOptions(options | 0x20 | 0x40); // PICKFOLDERS, FORCEFILESYSTEM
            dialog.SetTitle(LabelFor("Выберите папку для установки: внутри будет создана MiniMax Studio", "Choose the parent folder: MiniMax Studio will be created inside it"));
            dialog.SetOkButtonLabel(LabelFor("Выбрать папку", "Select folder"));
            Guid folder = new Guid("0AC0837C-BBF8-452A-850D-79D08E667CA7");
            Guid iid = new Guid("43826D1E-E718-42EE-BC55-A1E261C37BFE");
            SHGetKnownFolderItem(ref folder, 0, IntPtr.Zero, ref iid, out computer);
            dialog.SetFolder(computer);
            int hr = dialog.Show(owner);
            if (hr == unchecked((int)0x800704C7)) return null;
            if (hr < 0) Marshal.ThrowExceptionForHR(hr);
            dialog.GetResult(out result);
            IntPtr path; result.GetDisplayName(0x80058000, out path); // SIGDN_FILESYSPATH
            try { return Marshal.PtrToStringUni(path); } finally { Marshal.FreeCoTaskMem(path); }
        } finally {
            if (result != null) Marshal.ReleaseComObject(result);
            if (computer != null) Marshal.ReleaseComObject(computer);
            Marshal.ReleaseComObject(dialog);
        }
    }
    static readonly object stateLock = new object();
    static string latestStatus = "";
    static int stagePercent = -1;
    static volatile bool cancelled;
    static HttpWebRequest activeRequest;
    static bool committed;
    static long downloadBase, downloadCurrent, downloadTotal, networkBytes, lastBytes;
    static int currentPart, partCount;
    static bool downloading;
    static DateTime lastSample;
    [DllImport("user32.dll")] static extern bool SetProcessDPIAware();
    static void CheckCancelled() { if (cancelled) throw new OperationCanceledException(); }
    static bool CancelInstall() {
        HttpWebRequest pending;
        lock (stateLock) { if (committed) return false; cancelled = true; downloading = false; pending = activeRequest; }
        if (pending != null) ThreadPool.QueueUserWorkItem(delegate { pending.Abort(); });
        ShowStatus(LabelFor("Отмена установки, подождите…", "Cancelling installation, please wait…"));
        return true;
    }
    static void ShowStatus(string message) { lock (stateLock) latestStatus = message; }
    [ThreadStatic] static byte[] copyBuffer;
    static void CopyChecked(Stream input, Stream output) {
        var buffer = copyBuffer ?? (copyBuffer = new byte[262144]); int n;
        while (true) { CheckCancelled(); n = input.Read(buffer, 0, buffer.Length); if (n == 0) break; output.Write(buffer, 0, n); }
    }
    static string Config() {
        using (var s = Assembly.GetExecutingAssembly().GetManifestResourceStream("installer-url.txt"))
        using (var r = new StreamReader(s, Encoding.ASCII)) return r.ReadToEnd().Trim();
    }
    static string LongPath(string path) {
        return path.StartsWith(@"\\") ? @"\\?\UNC\" + path.Substring(2) : @"\\?\" + path;
    }
    static string Hash(string path) {
        using (var s = File.OpenRead(path)) using (var h = SHA256.Create())
            return BitConverter.ToString(h.ComputeHash(s)).Replace("-", "").ToLowerInvariant();
    }
    static void Get(Uri uri, string target) {
        if (uri.IsFile) File.Copy(uri.LocalPath, target);
        else {
            if (uri.Scheme != Uri.UriSchemeHttps) throw new Exception("Only HTTPS downloads are supported.");
            using (var w = new WebClient()) { w.Headers[HttpRequestHeader.UserAgent] = "MiniMax-Studio-Installer"; w.DownloadFile(uri, target); }
        }
    }
    static string HashChecked(Stream input) {
        using (var h = SHA256.Create()) {
            var buffer = new byte[262144]; int n;
            while (true) {
                CheckCancelled(); n = input.Read(buffer, 0, buffer.Length);
                if (n == 0) break;
                h.TransformBlock(buffer, 0, n, buffer, 0);
            }
            h.TransformFinalBlock(buffer, 0, 0);
            return BitConverter.ToString(h.Hash).Replace("-", "").ToLowerInvariant();
        }
    }
    static FileStream VerifiedPart(string path, long size, string expected) {
        if (!File.Exists(path)) return null;
        var input = File.OpenRead(path);
        try {
            {
                if (input.Length == size && HashChecked(input) == expected) {
                    input.Position = 0;
                    return input;
                }
            }
        } catch { input.Dispose(); throw; }
        input.Dispose();
        return null;
    }
    static FileStream Part(Uri manifest, string stage, string name, long size, string expected) {
        string local = manifest.IsFile ? new Uri(manifest, name).LocalPath :
            Path.Combine(Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location), name);
        FileStream found = VerifiedPart(local, size, expected);
        if (found != null) return found;
        if (manifest.IsFile) throw new InvalidDataException("Missing or damaged file: " + name);
        string target = Path.Combine(stage, name);
        for (int attempt = 0; attempt < 3; ++attempt) {
            try {
                long offset = File.Exists(target) ? new FileInfo(target).Length : 0;
                if (offset >= size) { File.Delete(target); offset = 0; }
                var req = (HttpWebRequest)WebRequest.Create(new Uri(manifest, name));
                lock (stateLock) { CheckCancelled(); activeRequest = req; }
                req.Timeout = 30000; req.ReadWriteTimeout = 30000;
                req.UserAgent = "MiniMax-Studio-Installer";
                if (offset > 0) req.AddRange(offset);
                lock (stateLock) { downloading = true; downloadCurrent = offset; }
                using (var reply = (HttpWebResponse)req.GetResponse()) {
                    if (reply.ResponseUri.Scheme != Uri.UriSchemeHttps) throw new InvalidDataException("HTTPS required.");
                    if (reply.StatusCode == HttpStatusCode.OK) offset = 0;
                    else if (reply.StatusCode != HttpStatusCode.PartialContent ||
                             !(reply.Headers["Content-Range"] ?? "").StartsWith("bytes " + offset + "-", StringComparison.Ordinal))
                        throw new InvalidDataException("Unexpected range for " + name);
                    lock (stateLock) { downloading = true; downloadCurrent = offset; }
                    using (var input = reply.GetResponseStream())
                    using (var output = new FileStream(target, offset == 0 ? FileMode.Create : FileMode.Append, FileAccess.Write)) {
                        var buffer = new byte[262144];
                        int n, last = -1;
                        while ((n = input.Read(buffer, 0, buffer.Length)) > 0) {
                            CheckCancelled();
                            if (output.Length + n > size) throw new InvalidDataException("Unexpected size for " + name);
                            output.Write(buffer, 0, n);
                            lock (stateLock) { downloadCurrent = output.Length; networkBytes += n; }
                            int pct = (int)(100L * output.Length / size);
                            if (pct != last) { ShowStatus(String.Format(LabelFor("Загрузка {0}: {1:N1} из {2:N1} МБ ({3}%)", "Downloading {0}: {1:N1} of {2:N1} MB ({3}%)"), name, output.Length / 1048576.0, size / 1048576.0, pct)); last = pct; }
                        }
                    }
                }
                lock (stateLock) { downloading = false; }
                ShowStatus(String.Format(LabelFor("Проверяем часть {0} из {1}", "Checking part {0} of {1}"), currentPart, partCount));
                found = VerifiedPart(target, size, expected);
                if (found != null) return found;
                throw new IOException("Incomplete or damaged file: " + name);
            } catch (Exception e) {
                CheckCancelled();
                if (attempt == 2 || (!(e is WebException) && !(e is IOException)))
                    throw new IOException(LabelFor("Не удалось получить ", "Could not download ") + name +
                        LabelFor(". Повторите установку или положите части выпуска рядом с установщиком. ",
                                 ". Retry setup or put the release parts next to the installer. ") + e.Message, e);
                System.Threading.Thread.Sleep(800 * (attempt + 1));
            } finally { lock (stateLock) { activeRequest = null; downloading = false; } }
        }
        throw new IOException(name);
    }
    static void Install(string location, string parent, string manifestHash) {
        var manifestUri = new Uri(location, UriKind.Absolute);
        if (!manifestUri.IsFile && manifestUri.Scheme != Uri.UriSchemeHttps) throw new Exception("Manifest must use HTTPS.");
        Directory.CreateDirectory(parent);
        string final = Path.Combine(Path.GetFullPath(parent), "MiniMax Studio");
        if (Directory.Exists(final) || File.Exists(final)) throw new Exception(LabelFor("В этом расположении уже есть MiniMax Studio. Выберите другую папку: существующие файлы не будут перезаписаны.", "MiniMax Studio already exists here. Choose another folder to keep existing files intact."));
        string stage = Path.Combine(Path.GetFullPath(parent), ".minimax-install-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(stage);
        try {
            ShowStatus(LabelFor("Загрузка сведений о выпуске...", "Downloading release details…"));
            string manifestFile = Path.Combine(stage, "manifest.json");
            if (manifestUri.IsFile) Get(manifestUri, manifestFile);
            else using (var source = Assembly.GetExecutingAssembly().GetManifestResourceStream("release-manifest.json"))
            using (var dest = File.Create(manifestFile)) source.CopyTo(dest);
            if (Hash(manifestFile) != manifestHash) throw new Exception(LabelFor("Манифест выпуска не соответствует установщику. Скачайте полный комплект заново.", "The release manifest does not match this installer. Download the complete set again."));
            var serializer = new JavaScriptSerializer(); serializer.MaxJsonLength = 4 * 1024 * 1024;
            var manifest = serializer.Deserialize<Dictionary<string, object>>(File.ReadAllText(manifestFile, Encoding.UTF8));
            if (Convert.ToInt32(manifest["format"]) != 1 || !Regex.IsMatch((string)manifest["version"], @"^[A-Za-z0-9_.-]+$")) throw new Exception("Invalid release manifest.");
            var parts = (System.Collections.ArrayList)manifest["parts"];
            if (parts.Count == 0 || parts.Count > 10000) throw new Exception("Invalid part count.");
            long total = 0;
            foreach (object raw in parts) {
                var item = (Dictionary<string, object>)raw;
                long bytes = Convert.ToInt64(item["bytes"]);
                if (bytes <= 0 || bytes >= 2147483648L) throw new Exception("Invalid part metadata.");
                total = checked(total + bytes);
            }
            lock (stateLock) { downloadTotal = total; partCount = parts.Count; downloadBase = 0; }
            string zip = Path.Combine(stage, "package.zip");
            using (var output = new FileStream(zip, FileMode.CreateNew, FileAccess.Write)) {
                for (int i = 0; i < parts.Count; ++i) {
                    lock (stateLock) { currentPart = i + 1; downloadCurrent = 0; }
                    ShowStatus(String.Format(LabelFor("Загрузка и проверка: часть {0} из {1}...", "Downloading and checking part {0} of {1}…"), i + 1, parts.Count));
                    var part = (Dictionary<string, object>)parts[i];
                    string name = (string)part["name"];
                    if (name != String.Format("lite.zip.part{0:D4}", i + 1)) throw new Exception("Invalid part name or order.");
                    long size = Convert.ToInt64(part["bytes"]);
                    string expected = (string)part["sha256"];
                    if (size <= 0 || size >= 2147483648L || !Regex.IsMatch(expected, @"^[0-9a-f]{64}$")) throw new Exception("Invalid part metadata.");
                    using (var input = Part(manifestUri, stage, name, size, expected)) CopyChecked(input, output);
                    lock (stateLock) { downloadBase += size; downloadCurrent = 0; }
                    string temporary = Path.Combine(stage, name);
                    if (File.Exists(temporary)) File.Delete(temporary);
                }
            }
            ShowStatus(LabelFor("Распаковка Studio. Это может занять несколько минут...", "Extracting Studio. This may take several minutes…"));
            string app = Path.Combine(stage, "app"); Directory.CreateDirectory(app);
            string prefix = Path.GetFullPath(app).TrimEnd(Path.DirectorySeparatorChar) + Path.DirectorySeparatorChar;
            var names = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            int extracted = 0;
            using (var archive = ZipFile.OpenRead(zip)) foreach (var entry in archive.Entries) {
                CheckCancelled();
                if ((extracted % 64) == 0) lock (stateLock) {
                    stagePercent = (int)(100L * extracted / archive.Entries.Count);
                    latestStatus = String.Format(LabelFor("Распаковка Studio · {0:N0} из {1:N0} файлов", "Extracting Studio · {0:N0} of {1:N0} files"), extracted, archive.Entries.Count);
                }
                ++extracted;
                string name = entry.FullName.Replace('/', Path.DirectorySeparatorChar);
                if (name.IndexOf(':') >= 0 || Path.IsPathRooted(name)) throw new Exception("Unsafe archive path.");
                string path = Path.GetFullPath(Path.Combine(app, name));
                if (!path.StartsWith(prefix, StringComparison.OrdinalIgnoreCase) || !names.Add(path)) throw new Exception("Unsafe or duplicate archive path.");
                path = LongPath(path);
                if (name.EndsWith("\\")) { Directory.CreateDirectory(path); continue; }
                Directory.CreateDirectory(Path.GetDirectoryName(path));
                using (var src = entry.Open()) using (var dst = new FileStream(path, FileMode.CreateNew, FileAccess.Write)) CopyChecked(src, dst);
            }
            File.Delete(zip);
            // Directory.Move is the commit point; it fails if another copy appears meanwhile.
            CheckCancelled();
            ComponentTerms.Save(app);
            SaveReceipt(stage, "app");
            lock (stateLock) { stagePercent = 100; latestStatus = LabelFor("Завершаем установку…", "Finishing setup…"); }
            // A newly extracted file can still have an open Windows handle. Never merge or overwrite.
            for (int attempt = 0; ; attempt++) {
                CheckCancelled();
                try { lock (stateLock) { CheckCancelled(); Directory.Move(app, final); committed = true; } break; }
                catch (Exception e) {
                    int code = e.HResult & 0xffff;
                    if (!(e is IOException || e is UnauthorizedAccessException) ||
                        (code != 5 && code != 32 && code != 33) || attempt >= 20 ||
                        Directory.Exists(final) || File.Exists(final)) throw;
                    ShowStatus(LabelFor("Завершаем установку. Ожидаем освобождения файлов…",
                                        "Finishing installation. Waiting for files to close…"));
                    System.Threading.Thread.Sleep(500);
                }
            }
        } finally { if (Directory.Exists(stage)) Directory.Delete(stage, true); }
    }
    static void SaveReceipt(string parent, string folder) {
        string settings = Directory.CreateDirectory(Path.Combine(parent, folder, "data", "private")).FullName;
        File.WriteAllText(Path.Combine(settings, "h3-terms-v1.accepted"), "h3-2026-08-02-v1");
    }
    [STAThread] static int Main(string[] args) {
        SetProcessDPIAware();
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        // Opt into modern path handling on .NET Framework 4.6.2+, before System.IO is used.
        var appContext = Type.GetType("System.AppContext");
        if (appContext != null) {
            var setSwitch = appContext.GetMethod("SetSwitch", new Type[] { typeof(string), typeof(bool) });
            if (setSwitch != null) {
                setSwitch.Invoke(null, new object[] { "Switch.System.IO.UseLegacyPathHandling", false });
                setSwitch.Invoke(null, new object[] { "Switch.System.IO.BlockLongPaths", false });
            }
        }
        bool accepted = args.Length > 0 && args[0] == "--accept-component-terms";
        if (accepted) args = new List<string>(args).GetRange(1,args.Length-1).ToArray();
        bool testLocal = args.Length == 3 && args[0] == "--test-local";
        bool testBound = args.Length == 2 && args[0] == "--test-bound";
        bool automatic = testLocal || testBound;
        if (automatic && !accepted) return 2;
        if (!automatic && !ComponentTerms.Confirm()) return 1;
        try {
            string[] config = Config().Split(new char[] { '\n' }, StringSplitOptions.RemoveEmptyEntries);
            if (config.Length != 2 || !Regex.IsMatch(config[1].Trim(), @"^[0-9a-f]{64}$")) throw new Exception("Invalid embedded release configuration.");
            string manifest = config[0].Trim(), manifestHash = config[1].Trim(), parent;
            if (manifest == "LOCAL") manifest = new Uri(Path.Combine(Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location), "manifest.json")).AbsoluteUri;
            if (testLocal) { manifest = new Uri(Path.GetFullPath(args[1])).AbsoluteUri; parent = args[2]; }
            else if (testBound) { parent = args[1]; }
            else {
                if (args.Length != 0) throw new Exception("Unsupported command line.");
                parent = "";
            }
            ServicePointManager.SecurityProtocol = SecurityProtocolType.Tls12;
            if (automatic) {
                Install(manifest, parent, manifestHash);
            } else {
                bool busy = false, closeWhenDone = false;
                using (var window = new SetupWindow(System.Globalization.CultureInfo.CurrentUICulture.TwoLetterISOLanguageName == "ru"))
                using (var timer = new System.Windows.Forms.Timer()) {
                    Action browse = delegate {
                        try { string selected = ChooseParent(window.Handle); if (selected != null) window.ParentPath = selected; }
                        catch (Exception ex) { window.ShowError(ex.Message); }
                    };
                    window.BrowseRequested += browse;
                    window.Shown += delegate { window.BeginInvoke(browse); };
                    string installed = null;
                    window.LaunchRequested += delegate {
                        try {
                            var launch = new System.Diagnostics.ProcessStartInfo(Path.Combine(installed, "MiniMax Studio.exe"));
                            launch.WorkingDirectory = installed;
                            launch.UseShellExecute = false;
                            System.Diagnostics.Process.Start(launch);
                            window.Close();
                        } catch (Exception ex) {
                            MessageBox.Show(window, ex.Message, "MiniMax Studio", MessageBoxButtons.OK, MessageBoxIcon.Error);
                        }
                    };
                    window.InstallRequested += delegate {
                        if (busy) return;
                        string selected = (window.ParentPath ?? "").Trim().Trim('"');
                        if (Regex.IsMatch(selected, @"^[A-Za-z]:$")) selected += @"\";
                        if (String.IsNullOrWhiteSpace(selected)) { window.ShowError(LabelFor("Выберите папку для установки.", "Choose a folder for installation.")); return; }
                        lock (stateLock) { cancelled = false; committed = false; latestStatus = ""; stagePercent = -1; downloading = false; downloadBase = downloadCurrent = downloadTotal = networkBytes = lastBytes = 0; lastSample = DateTime.UtcNow; }
                        busy = true; window.SetBusy(true);
                        window.ShowProgress(LabelFor("Подготовка к установке…", "Preparing installation…"), -1);
                        timer.Start();
                        ThreadPool.QueueUserWorkItem(delegate {
                            Exception failure = null;
                            try { Install(manifest, selected, manifestHash); }
                            catch (Exception ex) { failure = ex; }
                            window.BeginInvoke((MethodInvoker)delegate {
                                timer.Stop(); busy = false;
                                if (closeWhenDone && (failure == null || failure is OperationCanceledException)) { window.Close(); return; }
                                closeWhenDone = false;
                                if (failure is OperationCanceledException) window.ShowCancelled(LabelFor("Можно выбрать другую папку и запустить установку снова.", "You can choose another folder and start setup again."));
                                else if (failure != null) window.ShowError(failure.Message);
                                else {
                                    installed = Path.Combine(Path.GetFullPath(selected), "MiniMax Studio");
                                    window.ShowSuccess(LabelFor("Запустите Studio, чтобы выбрать модели в мастере первой настройки.", "Launch Studio to choose models in the first-run wizard."));
                                }
                            });
                        });
                    };
                    window.CancelRequested += delegate { if (busy && CancelInstall()) window.ShowCancelling(); };
                    window.FormClosing += delegate(object sender, FormClosingEventArgs e) {
                        if (busy) { e.Cancel = true; closeWhenDone = true; if (CancelInstall()) window.ShowCancelling(); }
                    };
                    timer.Interval = 1000;
                    timer.Tick += delegate {
                        string message; int percent = -1;
                        lock (stateLock) {
                            message = latestStatus; percent = stagePercent;
                            if (downloading && downloadTotal > 0) {
                                long done = downloadBase + downloadCurrent;
                                DateTime now = DateTime.UtcNow;
                                double elapsed = (now - lastSample).TotalSeconds;
                                double speed = elapsed > 0 ? Math.Max(0, networkBytes - lastBytes) / 1048576.0 / elapsed : 0;
                                lastBytes = networkBytes; lastSample = now;
                                percent = (int)Math.Min(100, 100.0 * done / downloadTotal);
                                message = String.Format(LabelFor("Часть {0} из {1} · {2:N1} из {3:N1} МБ\nСкорость: {4:N2} МБ/с", "Part {0} of {1} · {2:N1} of {3:N1} MB\nSpeed: {4:N2} MB/s"), currentPart, partCount, done / 1048576.0, downloadTotal / 1048576.0, speed);
                            } else { lastBytes = networkBytes; lastSample = DateTime.UtcNow; }
                        }
                        window.ShowProgress(message, percent);
                    };
                    Application.Run(window);
                }
            }
            return 0;
        } catch (Exception ex) {
            if (!automatic) MessageBox.Show(ex.Message, "MiniMax Studio: installation failed", MessageBoxButtons.OK, MessageBoxIcon.Error);
            else File.WriteAllText(Path.Combine(testLocal ? args[2] : args[1], "installer-test-error.txt"), ex.ToString());
            return 1;
        }
    }
}
