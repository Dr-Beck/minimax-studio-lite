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
using Microsoft.Win32.SafeHandles;

[assembly: AssemblyTitle("MiniMax Studio Lite Setup")]
[assembly: AssemblyDescription("Windows installer for the independent MiniMax Studio Lite project")]
[assembly: AssemblyProduct("MiniMax Studio Lite")]
[assembly: AssemblyVersion("1.175.0.0")]
[assembly: AssemblyFileVersion("1.175.0.0")]
[assembly: System.Runtime.Versioning.TargetFramework(".NETFramework,Version=v4.6.2")]

internal static partial class Installer {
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
    static Transfer activeTransfer;
    [ThreadStatic] static NetworkPath installNetwork;
    static int streamCount;
    static string routeNotice = "";
    static bool committed, committing, cacheSaved;
    static long downloadBase, downloadCurrent, downloadTotal, networkBytes, lastBytes;
    static int currentPart, partCount;
    static bool downloading, resumed;
    static DateTime lastSample;
    static double smoothedSpeed;
    static int steadySamples;
    [DllImport("user32.dll")] static extern bool SetProcessDPIAware();
    static void CheckCancelled() { if (cancelled) throw new OperationCanceledException(); }
    static bool CancelInstall() {
        Transfer pending;
        lock (stateLock) { if (committed || committing) return false; cancelled = true; downloading = false; pending = activeTransfer; }
        if (pending != null) ThreadPool.QueueUserWorkItem(delegate { pending.Stop(); });
        ShowStatus(LabelFor("Отмена установки, подождите…", "Cancelling installation, please wait…"));
        return true;
    }
    static void ShowStatus(string message) { lock (stateLock) latestStatus = message; }
    [ThreadStatic] static byte[] copyBuffer;
    static void CopyChecked(Stream input, Stream output, Action<int> written = null) {
        var buffer = copyBuffer ?? (copyBuffer = new byte[262144]); int n;
        while (true) {
            CheckCancelled();
            n = input.Read(buffer, 0, buffer.Length);
            if (n == 0) break;
            output.Write(buffer, 0, n);
            if (written != null) written(n);
        }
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
    // A held directory handle prevents replacement while its children are in use.
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    static extern SafeFileHandle CreateFile(string path, uint access, uint share, IntPtr security, uint creation, uint flags, IntPtr template);
    [DllImport("kernel32.dll", SetLastError = true)]
    static extern bool GetFileInformationByHandle(SafeFileHandle file, out FileInfoNative info);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    static extern bool CreateDirectory(string path, IntPtr security);
    [StructLayout(LayoutKind.Sequential)]
    struct FileInfoNative {
        public uint attributes, creationLow, creationHigh, accessLow, accessHigh, writeLow, writeHigh;
        public uint volume, sizeHigh, sizeLow, links, indexHigh, indexLow;
    }
    [DllImport("kernel32.dll", SetLastError = true)]
    static extern bool SetFileInformationByHandle(SafeFileHandle file, int infoClass, ref byte info, uint size);
    static void DeleteCacheFile(string path) {
        if (!File.Exists(path)) return;
        using (var handle = OpenSafe(path, DeleteAccess, 0, 3, false)) {
            byte disposition = 1;
            if (!SetFileInformationByHandle(handle, 4, ref disposition, 1)) throw new System.ComponentModel.Win32Exception(Marshal.GetLastWin32Error());
        }
    }
    const uint ReadAccess = 0x80000000, WriteAccess = 0x40000000, DeleteAccess = 0x00010000;
    const uint OpenReparse = 0x00200000, BackupSemantics = 0x02000000, Reparse = 0x400;
    static SafeFileHandle OpenSafe(string path, uint access, uint share, uint mode, bool directory) {
        SafeFileHandle handle;
        for(int attempt=0;;attempt++) {
            handle=CreateFile(path,access,share,IntPtr.Zero,mode,OpenReparse | (directory ? BackupSemantics : 0),IntPtr.Zero);
            if(!handle.IsInvalid) break;
            int error=Marshal.GetLastWin32Error();handle.Dispose();
            if((error!=32 && error!=33 && error!=5) || attempt>=10)
                throw new System.ComponentModel.Win32Exception(error,"Cannot safely open "+path+" ("+error+")");
            Thread.Sleep(40+attempt*30);
        }
        FileInfoNative info;
        if (!GetFileInformationByHandle(handle, out info)) { int error = Marshal.GetLastWin32Error(); handle.Dispose(); throw new System.ComponentModel.Win32Exception(error); }
        if ((info.attributes & Reparse) != 0 || (!directory && (info.links != 1 || (info.attributes & 0x10) != 0)) || (directory && (info.attributes & 0x10) == 0)) {
            handle.Dispose(); throw new IOException("Unsafe cache path: " + path);
        }
        return handle;
    }
    sealed class CreatedDirectory {
        public string Path;
        public uint Volume, IndexHigh, IndexLow;
    }
    static void HoldDirectories(string path, List<SafeFileHandle> handles, List<CreatedDirectory> created = null) {
        var missing = new Stack<string>();
        string current = Path.GetFullPath(path);
        while (!Directory.Exists(current)) {
            missing.Push(current);
            string previous = Path.GetDirectoryName(current.TrimEnd(Path.DirectorySeparatorChar));
            if (String.IsNullOrEmpty(previous) || previous == current) throw new IOException("Invalid installation path.");
            current = previous;
        }
        var parents = new Stack<string>();
        for (string at = current; !String.IsNullOrEmpty(at); ) {
            parents.Push(at);
            if (String.Equals(at.TrimEnd(Path.DirectorySeparatorChar), Path.GetPathRoot(at).TrimEnd(Path.DirectorySeparatorChar), StringComparison.OrdinalIgnoreCase)) break;
            string next = Path.GetDirectoryName(at.TrimEnd(Path.DirectorySeparatorChar));
            if (String.IsNullOrEmpty(next) || String.Equals(next, at, StringComparison.OrdinalIgnoreCase)) break;
            at = next;
        }
        while (parents.Count != 0) handles.Add(OpenSafe(parents.Pop(), 0, 3, 3, true));
        while (missing.Count != 0) {
            string dir = missing.Pop();
            bool made = CreateDirectory(dir, IntPtr.Zero);
            if (!made && Marshal.GetLastWin32Error() != 183)
                throw new System.ComponentModel.Win32Exception(Marshal.GetLastWin32Error());
            var handle = OpenSafe(dir, 0, 3, 3, true);
            handles.Add(handle);
            if (made && created != null) {
                FileInfoNative info;
                if (!GetFileInformationByHandle(handle, out info)) throw new System.ComponentModel.Win32Exception(Marshal.GetLastWin32Error());
                created.Add(new CreatedDirectory { Path = dir, Volume = info.volume, IndexHigh = info.indexHigh, IndexLow = info.indexLow });
            }
        }
    }
    // Roll back only empty directories created by this transaction. Open the
    // exact original directory by identity while its parents are held; never
    // follow a replacement junction or recursively remove user data.
    static void RemoveCreatedDirectories(List<CreatedDirectory> created) {
        for (int i = created.Count - 1; i >= 0; --i) {
            var row = created[i]; var parents = new List<SafeFileHandle>();
            try {
                string parent = Path.GetDirectoryName(row.Path);
                if (!Directory.Exists(parent)) continue;
                HoldDirectories(parent, parents);
                using (var handle = OpenSafe(row.Path, DeleteAccess, 3, 3, true)) {
                    FileInfoNative info;
                    if (!GetFileInformationByHandle(handle, out info)) continue;
                    if (info.volume != row.Volume || info.indexHigh != row.IndexHigh || info.indexLow != row.IndexLow) continue;
                    byte disposition = 1;
                    SetFileInformationByHandle(handle, 4, ref disposition, 1); // non-empty folders are retained
                }
            } catch (IOException) {} catch (UnauthorizedAccessException) {} catch (System.ComponentModel.Win32Exception) {}
            finally { foreach (var handle in parents) handle.Dispose(); }
        }
    }
    static FileStream SafeCacheFile(string path, FileAccess access, FileMode mode) {
        uint desired = access == FileAccess.Read ? ReadAccess : ReadAccess | WriteAccess;
        uint creation = mode == FileMode.CreateNew ? 1u : mode == FileMode.Open ? 3u : 4u;
        var handle = OpenSafe(path, desired, 0, creation, false);
        try { return new FileStream(handle, access); } catch { handle.Dispose(); throw; }
    }
    static FileStream CacheVerifiedPart(string path, long size, string expected) {
        if (!File.Exists(path)) return null;
        FileStream input = SafeCacheFile(path, FileAccess.Read, FileMode.Open);
        try {
            if (input.Length == size && HashChecked(input) == expected) { input.Position = 0; return input; }
        } catch { input.Dispose(); throw; }
        input.Dispose(); return null;
    }
    static FileStream Part(Uri manifest, string cache, string name, long size, string expected) {
        string local = manifest.IsFile ? new Uri(manifest, name).LocalPath :
            Path.Combine(Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location), name);
        FileStream found = VerifiedPart(local, size, expected);
        if (found != null) return found;
        if (manifest.IsFile) throw new InvalidDataException("Missing or damaged file: " + name);
        string target = Path.Combine(cache, name);
        found = CacheVerifiedPart(target, size, expected);
        if (found != null) { lock (stateLock) { cacheSaved = true; resumed = true; } return found; }
        for (int pass = 0; pass < 2; ++pass) {
            CheckCancelled();
            var transfer = new Transfer(new Uri(manifest, name), target, size);
            lock (stateLock) { CheckCancelled(); activeTransfer = transfer; streamCount = 0; routeNotice = ""; }
            try { transfer.Run(); }
            finally { lock (stateLock) { activeTransfer = null; downloading = false; streamCount = 0; routeNotice = ""; } }
            ShowStatus(String.Format(LabelFor("Проверяем часть {0} из {1}", "Checking part {0} of {1}"), currentPart, partCount));
            found = CacheVerifiedPart(target, size, expected);
            if (found != null) {
                try { Transfer.ClearBlocks(target,size); }
                catch { found.Dispose();throw; }
                return found;
            }
            DeleteCacheFile(target);
            Transfer.ClearBlocks(target, size);
            ShowStatus(LabelFor("Часть повреждена. Скачиваем заново…", "Part failed verification. Downloading again…"));
        }
        throw new IOException(LabelFor("Не удалось проверить файл ", "Verification failed for ") + name);
    }
    static void Install(string location, string parent, string manifestHash, bool remember=false, bool fresh=false) {
        installNetwork=new NetworkPath();
        if (!Regex.IsMatch(manifestHash ?? "", @"^[0-9a-f]{64}$")) throw new InvalidDataException("Invalid manifest hash.");
        var manifestUri = new Uri(location, UriKind.Absolute);
        if (!manifestUri.IsFile && manifestUri.Scheme != Uri.UriSchemeHttps) throw new Exception("Manifest must use HTTPS.");
        parent = new DirectoryInfo(Path.GetFullPath(parent)).FullName;
        if (parent.Length > Path.GetPathRoot(parent).Length) parent=parent.TrimEnd(Path.DirectorySeparatorChar);
        var heldDirectories = new List<SafeFileHandle>();
        Mutex mutex = null; bool mutexHeld = false;
        FileStream cacheLock = null;
        string cache = null;
        try {
        HoldDirectories(parent, heldDirectories);
        FileInfoNative parentInfo;
        if (!GetFileInformationByHandle(heldDirectories[heldDirectories.Count - 1], out parentInfo))
            throw new System.ComponentModel.Win32Exception(Marshal.GetLastWin32Error());
        string identity = String.Format("{0:X8}-{1:X8}{2:X8}", parentInfo.volume, parentInfo.indexHigh, parentInfo.indexLow);
        mutex = new Mutex(false, @"Global\MiniMaxStudioInstall-" + identity);
        try { mutexHeld = mutex.WaitOne(0); } catch (AbandonedMutexException) { mutexHeld = true; }
        if (!mutexHeld) throw new IOException(LabelFor("Установка в эту папку уже выполняется.", "An installation to this folder is already running."));
        string final = Path.Combine(Path.GetFullPath(parent), "MiniMax Studio");
        if (Directory.Exists(final) || File.Exists(final)) throw new Exception(LabelFor("В этом расположении уже есть MiniMax Studio. Выберите другую папку: существующие файлы не будут перезаписаны.", "MiniMax Studio already exists here. Choose another folder to keep existing files intact."));
        cache = Path.Combine(parent, ".minimax-download-" + manifestHash);
        if (!Directory.Exists(cache)) {
            // Prepare the ownership marker before publishing the cache directory.
            // A crash cannot leave an ambiguous empty destination behind.
            string initial = Path.Combine(parent, ".minimax-cache-init-" + Guid.NewGuid().ToString("N"));
            if (!CreateDirectory(initial, IntPtr.Zero)) throw new System.ComponentModel.Win32Exception(Marshal.GetLastWin32Error());
            try {
                using (var initialHandle = OpenSafe(initial, 0, 3, 3, true))
                using (var markerFile = SafeCacheFile(Path.Combine(initial, "owner.txt"), FileAccess.ReadWrite, FileMode.CreateNew))
                using (var writer = new StreamWriter(markerFile, Encoding.ASCII)) writer.Write("MiniMax Studio installer cache v1 " + manifestHash);
                try { Directory.Move(initial, cache); }
                catch (IOException) { if (!Directory.Exists(cache)) throw; }
            } finally { if (Directory.Exists(initial)) Directory.Delete(initial, true); }
        }
        heldDirectories.Add(OpenSafe(cache, 0, 3, 3, true));
        string marker = Path.Combine(cache, "owner.txt");
        string cacheLockPath = Path.Combine(cache, "install.lock");
        if (!File.Exists(marker)) throw new IOException(LabelFor("Папка кэша занята другими данными. Выберите другую папку установки.", "The cache folder contains other data. Choose another installation folder."));
        using (var markerFile = SafeCacheFile(marker, FileAccess.Read, FileMode.Open)) {
            if (markerFile.Length > 128) throw new IOException("Unrecognized installer cache.");
            using (var reader = new StreamReader(markerFile, Encoding.ASCII))
                if (reader.ReadToEnd() != "MiniMax Studio installer cache v1 " + manifestHash) throw new IOException("Unrecognized installer cache.");
        }
        cacheLock = SafeCacheFile(cacheLockPath, FileAccess.ReadWrite, FileMode.OpenOrCreate);
        if(remember) Bookmark.Remember(parent,manifestHash);
        string stage = Path.Combine(Path.GetFullPath(parent), ".minimax-install-" + Guid.NewGuid().ToString("N"));
        if (!CreateDirectory(stage, IntPtr.Zero)) throw new System.ComponentModel.Win32Exception(Marshal.GetLastWin32Error());
        SafeFileHandle stageHandle = OpenSafe(stage, 0, 3, 3, true);
        try {
            ShowStatus(LabelFor("Загрузка сведений о выпуске...", "Downloading release details…"));
            string manifestFile = Path.Combine(stage, "manifest.json");
            if (manifestUri.IsFile) Get(manifestUri, manifestFile);
            else using (var source = Assembly.GetExecutingAssembly().GetManifestResourceStream(compatibleBase ? CompatibleManifest : "release-manifest.json"))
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
            if(fresh) {
                for(int i=0;i<parts.Count;i++) {
                    CheckCancelled();
                    string file=Path.Combine(cache,PartFile(i+1));
                    DeleteCacheFile(file);
                    Transfer.ClearBlocks(file,Convert.ToInt64(((Dictionary<string,object>)parts[i])["bytes"]));
                }
            }
            string zip = Path.Combine(stage, "package.zip");
            using (var output = new FileStream(zip, FileMode.CreateNew, FileAccess.Write)) {
                for (int i = 0; i < parts.Count; ++i) {
                    lock (stateLock) { currentPart = i + 1; downloadCurrent = 0; }
                    ShowStatus(String.Format(LabelFor("Загрузка и проверка: часть {0} из {1}...", "Downloading and checking part {0} of {1}…"), i + 1, parts.Count));
                    var part = (Dictionary<string, object>)parts[i];
                    string name = (string)part["name"];
                    if (name != PartFile(i+1)) throw new Exception("Invalid part name or order.");
                    long size = Convert.ToInt64(part["bytes"]);
                    string expected = (string)part["sha256"];
                    if (size <= 0 || size >= 2147483648L || !Regex.IsMatch(expected, @"^[0-9a-f]{64}$")) throw new Exception("Invalid part metadata.");
                    using (var input = Part(manifestUri, cache, name, size, expected)) CopyChecked(input, output);
                    lock (stateLock) { downloadBase += size; downloadCurrent = 0; }

                }
            }
            ShowStatus(LabelFor("Распаковка Studio. Это может занять несколько минут...", "Extracting Studio. This may take several minutes…"));
            string app = Path.Combine(stage, "app"); Directory.CreateDirectory(app);
            string prefix = Path.GetFullPath(app).TrimEnd(Path.DirectorySeparatorChar) + Path.DirectorySeparatorChar;
            var names = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            int extracted = 0;
            using (var archive = ZipFile.OpenRead(zip)) {
                long unpacked = 0, unpackTotal = 0;
                foreach (var item in archive.Entries) unpackTotal = checked(unpackTotal + item.Length);
                var clock = System.Diagnostics.Stopwatch.StartNew();
                long nextReport = 0;
                Action<int> report = delegate(int length) {
                    unpacked += length;
                    if (clock.ElapsedMilliseconds < nextReport) return;
                    nextReport = clock.ElapsedMilliseconds + 200;
                    lock (stateLock) {
                        if (cancelled) return;
                        stagePercent = (int)Math.Min(99, 100.0 * unpacked / Math.Max(1L, unpackTotal));
                        latestStatus = String.Format(LabelFor(
                            "Распаковка Studio · файл {0:N0} из {1:N0}\nРаспаковано {2:N1} из {3:N1} МБ",
                            "Extracting Studio · file {0:N0} of {1:N0}\nExtracted {2:N1} of {3:N1} MB"),
                            extracted, archive.Entries.Count, unpacked / 1000000.0, unpackTotal / 1000000.0);
                    }
                };
                foreach (var entry in archive.Entries) {
                    CheckCancelled();
                    ++extracted;
                    string name = entry.FullName.Replace('/', Path.DirectorySeparatorChar);
                    if (name.IndexOf(':') >= 0 || Path.IsPathRooted(name)) throw new Exception("Unsafe archive path.");
                    string path = Path.GetFullPath(Path.Combine(app, name));
                    if (!path.StartsWith(prefix, StringComparison.OrdinalIgnoreCase) || !names.Add(path)) throw new Exception("Unsafe or duplicate archive path.");
                    path = LongPath(path);
                    if (name.EndsWith("\\")) { Directory.CreateDirectory(path); continue; }
                    Directory.CreateDirectory(Path.GetDirectoryName(path));
                    using (var src = entry.Open()) using (var dst = new FileStream(path, FileMode.CreateNew, FileAccess.Write)) CopyChecked(src, dst, report);
                }
            }
            File.Delete(zip);
            // Directory.Move is the commit point; it fails if another copy appears meanwhile.
            CheckCancelled();
            if (HasWizard()) ApplyWizard(app, false);
            ComponentTerms.Save(app);
            SaveReceipt(stage, "app");
            lock (stateLock) { stagePercent = 100; latestStatus = LabelFor("Завершаем установку…", "Finishing setup…"); }
            // A newly extracted file can still have an open Windows handle. Never merge or overwrite.
            for (int attempt = 0; ; attempt++) {
                CheckCancelled();
                try {
                    lock (stateLock) { CheckCancelled(); committing = true; }
                    try { Directory.Move(app, final); lock (stateLock) committed = true; }
                    finally { lock (stateLock) committing = false; }
                    break;
                }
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
            // Delete only the declared part files, using their non-reparse handles.
            foreach (object raw in parts) {
                var item = (Dictionary<string, object>)raw;
                try {
                    string file = Path.Combine(cache, (string)item["name"]);
                    DeleteCacheFile(file);
                    Transfer.ClearBlocks(file, Convert.ToInt64(item["bytes"]));
                }
                catch { /* Installation succeeded; leave any undeletable cache for manual cleanup. */ }
            }
        } finally {
            stageHandle.Dispose();
            try { if (Directory.Exists(stage)) Directory.Delete(stage, true); }
            catch (IOException) { if (!committed) throw; }
            catch (UnauthorizedAccessException) { if (!committed) throw; }
        }
        } finally {
            bool saved = false;
            if (cacheLock != null && cache != null && !committed) {
                try {
                    foreach (string file in Directory.GetFiles(cache, "lite*.zip.part*")) {
                        if (!Regex.IsMatch(Path.GetFileName(file), @"^lite(?:-cu128)?\.zip\.part[0-9]{4,}(?:\.block-[0-9]+)?$")) continue;
                        using (var probe = SafeCacheFile(file, FileAccess.Read, FileMode.Open))
                            if (probe.Length > 0) { saved = true; break; }
                    }
                } catch { saved = false; }
            }
            lock (stateLock) cacheSaved = saved;
            if(committed && remember) Bookmark.Forget(parent,manifestHash);
            if (cacheLock != null) cacheLock.Dispose();
            // Remove only our two metadata files after a successful install.
            // Never recursively remove a shared or unexpectedly populated cache.
            if (committed && cacheLock != null) {
                try {
                    if (Directory.GetFileSystemEntries(cache).Length==2) {
                        DeleteCacheFile(Path.Combine(cache,"install.lock"));
                        DeleteCacheFile(Path.Combine(cache,"owner.txt"));
                        heldDirectories[heldDirectories.Count-1].Dispose();
                        Directory.Delete(cache,false);
                    }
                } catch (IOException) {} catch (UnauthorizedAccessException) {}
                  catch (System.ComponentModel.Win32Exception) {}
            }
            for (int i = heldDirectories.Count - 1; i >= 0; --i) heldDirectories[i].Dispose();
            if (mutexHeld) mutex.ReleaseMutex();
            if (mutex != null) mutex.Dispose();
        }
    }
    static void SaveReceipt(string parent, string folder) {
        string settings = Directory.CreateDirectory(Path.Combine(parent, folder, "data", "private")).FullName;
        File.WriteAllText(Path.Combine(settings, "h3-terms-v1.accepted"), "h3-2026-08-02-v1");
    }
    [STAThread] static int Main(string[] args) {
        // Legacy path checks reject extended Windows paths. Set the defaults
        // before WinForms can cause System.IO to cache its compatibility mode.
        var appContext = Type.GetType("System.AppContext");
        if (appContext != null) {
            var setSwitch = appContext.GetMethod("SetSwitch", new Type[] { typeof(string), typeof(bool) });
            if (setSwitch != null) {
                setSwitch.Invoke(null, new object[] { "Switch.System.IO.UseLegacyPathHandling", false });
                setSwitch.Invoke(null, new object[] { "Switch.System.IO.BlockLongPaths", false });
            }
        }
        return Run(args);
    }
    [System.Runtime.CompilerServices.MethodImpl(System.Runtime.CompilerServices.MethodImplOptions.NoInlining)]
    static int Run(string[] args) {
        SetProcessDPIAware();
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        bool accepted = args.Length > 0 && args[0] == "--accept-component-terms";
        if (accepted) args = new List<string>(args).GetRange(1,args.Length-1).ToArray();
        bool testLocal = args.Length == 3 && args[0] == "--test-local";
        bool testBound = args.Length == 2 && args[0] == "--test-bound";
        bool updateOnly = args.Length == 2 && args[0] == "--update-lite";
        bool automatic = testLocal || testBound || updateOnly;
        if (automatic && !accepted) return 2;
        try {
            string[] config = Config().Split(new char[] { '\n' }, StringSplitOptions.RemoveEmptyEntries);
            if (config.Length != 2 || !Regex.IsMatch(config[1].Trim(), @"^[0-9a-f]{64}$")) throw new Exception("Invalid embedded release configuration.");
            string manifest = config[0].Trim(), manifestHash = config[1].Trim(), parent;
            if (manifest == "LOCAL") manifest = new Uri(Path.Combine(Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location), "manifest.json")).AbsoluteUri;
            if (testLocal) { manifest = new Uri(Path.GetFullPath(args[1])).AbsoluteUri; parent = args[2]; }
            else if (testBound || updateOnly) { parent = args[1]; }
            else {
                if (args.Length != 0) throw new Exception("Unsupported command line.");
                parent = "";
            }
            if (!updateOnly) SelectBase(ref manifest,ref manifestHash);
            ServicePointManager.SecurityProtocol = SecurityProtocolType.Tls12;
            if (automatic) {
                if (updateOnly) FinishSetup(ExistingLite(parent) ?? Path.GetFullPath(parent), true);
                else {
                    Install(manifest, parent, manifestHash);
                    FinishSetup(Path.Combine(Path.GetFullPath(parent),"MiniMax Studio"),false);
                }
            } else {
                var saved=Bookmark.Find(manifestHash);
                if((saved==null || !saved.Accepted) && !ComponentTerms.Confirm()) return 1;
                bool busy = false, closeWhenDone = false;
                using (var window = new SetupWindow(System.Globalization.CultureInfo.CurrentUICulture.TwoLetterISOLanguageName == "ru"))
                using (var timer = new System.Windows.Forms.Timer()) {
                    bool installedPathChosen=false;
                    Action browse = delegate {
                        installedPathChosen=true;
                        try { string selected = ChooseParent(window.Handle); if (selected != null) window.ParentPath = selected; }
                        catch (Exception ex) { window.ShowError(ex.Message); }
                    };
                    window.BrowseRequested += browse;
                    window.FindInstalled=ExistingLite;
                    window.InstalledAction=CheckInstalled;
                    window.SavedBytes=delegate(string folder) { return Bookmark.Saved(folder,manifestHash); };
                    window.Shown += delegate {
                        if(saved!=null) window.OfferResume(saved.Parent,Math.Max(0,Bookmark.Saved(saved.Parent,manifestHash)));
                        else {
                            ThreadPool.QueueUserWorkItem(delegate {
                                string found=RegisteredLite();
                                try {
                                    window.BeginInvoke((MethodInvoker)delegate {
                                        if(busy || installedPathChosen || !String.IsNullOrWhiteSpace(window.ParentPath)) return;
                                        if(found==null) browse();
                                        else window.OfferInstalled(found);
                                    });
                                } catch(InvalidOperationException) {}
                            });
                        }
                    };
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
                        lock (stateLock) { cancelled = false; committed = false; committing = false; cacheSaved = false; resumed = false; latestStatus = ""; stagePercent = -1; downloading = false; downloadBase = downloadCurrent = downloadTotal = networkBytes = lastBytes = 0; lastSample = DateTime.UtcNow; smoothedSpeed = 0; steadySamples = 0; }
                        string update;
                        ExistingAction action=ExistingAction.Update;
                        try {
                            update = ExistingLite(selected);
                            if (update!=null) action=CheckInstalled(update);
                        }
                        catch (Exception ex) { window.ShowError(ex.Message); return; }
                        if (update != null && action==ExistingAction.Update && MessageBox.Show(window, LabelFor(
                            "Обновить Studio до 1.174? Сначала закройте Studio. Модели, проекты и настройки сохранятся.",
                            "Update Studio to 1.174? Close Studio first. Models, projects and settings will be kept.")
                            + (!File.Exists(Path.Combine(update,"MiniMax Studio.exe")) ? LabelFor(
                                "\nЗапускатель отсутствует. Проверьте журнал защиты. Мастер установит запускатель нового выпуска после проверки установки.",
                                "\nThe launcher is missing. Check your protection history. Setup will install the new release launcher after verifying the installation.") : "")
                            + "\n\n" + update, "MiniMax Studio Lite", MessageBoxButtons.YesNo, MessageBoxIcon.Question) != DialogResult.Yes) return;
                        bool fresh=window.FreshStart;
                        if (update != null) window.SetDestination(update);
                        busy = true; window.SetBusy(true);
                        window.ShowProgress(update != null ? LabelFor("Проверяем установку…", "Checking installation…") : LabelFor("Подготовка к установке…", "Preparing installation…"), -1);
                        timer.Start();
                        ThreadPool.QueueUserWorkItem(delegate {
                            Exception failure = null;
                            string result=null, folder=null;
                            try {
                                folder=update ?? Path.Combine(Path.GetFullPath(selected),"MiniMax Studio");
                                if (update==null) Install(manifest, selected, manifestHash,true,fresh);
                                result=FinishSetup(folder,update!=null);
                            }
                            catch (Exception ex) { failure = ex; }
                            window.BeginInvoke((MethodInvoker)delegate {
                                timer.Stop(); busy = false;
                                if (closeWhenDone && (failure == null || failure is OperationCanceledException)) { window.Close(); return; }
                                closeWhenDone = false;
                                if (failure is OperationCanceledException && cacheSaved) {
                                    window.SetBusy(false);
                                    window.OfferResume(selected,Math.Max(0,Bookmark.Saved(selected,manifestHash)));
                                }
                                else if (failure is OperationCanceledException) window.ShowCancelled(LabelFor("Можно выбрать папку и запустить установку снова.", "Choose a folder and start setup again."));
                                else if (failure != null) window.ShowError(failure.Message + (cacheSaved ? LabelFor("\nЗагруженные части сохранены. Повторите установку в ту же папку, чтобы продолжить.", "\nDownloaded parts were saved. Retry in the same folder to resume.") : ""));
                                else {
                                    installed=folder;
                                    window.SetDestination(installed);
                                    window.ShowSuccess(result);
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
                                double speed = elapsed > 0 ? Math.Max(0, networkBytes - lastBytes) / 1000000.0 / elapsed : 0;
                                lastBytes = networkBytes; lastSample = now;
                                percent = (int)Math.Min(100, 100.0 * done / downloadTotal);
                                if (speed <= 0) { smoothedSpeed = 0; steadySamples = 0; }
                                else {
                                    if (smoothedSpeed > 0 && (speed > smoothedSpeed * 2 || speed * 2 < smoothedSpeed)) steadySamples = 0;
                                    smoothedSpeed = smoothedSpeed == 0 ? speed : 0.25 * speed + 0.75 * smoothedSpeed;
                                    ++steadySamples;
                                }
                                string eta = "";
                                if (steadySamples >= 4 && smoothedSpeed > 0) {
                                    double seconds = (downloadTotal - done) / (smoothedSpeed * 1000000.0);
                                    if (seconds >= 0 && seconds < 8640000)
                                        eta = String.Format(LabelFor(" · Осталось примерно {0:N0} мин", " · About {0:N0} min left"), Math.Max(1, Math.Ceiling(seconds / 60)));
                                }
                                message = String.Format(resumed ? LabelFor("Продолжение: часть {0} из {1} · {2:N1} из {3:N1} МБ\nСкорость: {4:N2} МБ/с{5}", "Resuming: part {0} of {1} · {2:N1} of {3:N1} MB\nSpeed: {4:N2} MB/s{5}") : LabelFor("Часть {0} из {1} · {2:N1} из {3:N1} МБ\nСкорость: {4:N2} МБ/с{5}", "Part {0} of {1} · {2:N1} of {3:N1} MB\nSpeed: {4:N2} MB/s{5}"), currentPart, partCount, done / 1000000.0, downloadTotal / 1000000.0, speed, eta);
                                int line = message.IndexOf('\n');
                                if (line >= 0) message = message.Insert(line, " · " + LabelFor("Потоков: ", "Streams: ") + streamCount + routeNotice);
                            } else { lastBytes = networkBytes; lastSample = DateTime.UtcNow; smoothedSpeed = 0; steadySamples = 0; }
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
