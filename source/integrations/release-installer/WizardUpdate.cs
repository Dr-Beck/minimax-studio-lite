using System;
using System.IO;
using System.IO.Compression;
using System.Text;
using System.Reflection;
using System.Collections.Generic;
using System.Text.RegularExpressions;
using Microsoft.Win32.SafeHandles;

internal static partial class Installer {
    static bool HasWizard() {
        return Array.IndexOf(Assembly.GetExecutingAssembly().GetManifestResourceNames(), "wizard.zip") >= 0;
    }

    static string ExistingLite(string selected) {
        if (!HasWizard()) return null;
        string root = Path.GetFullPath(selected);
        foreach (string path in new [] { root, Path.Combine(root, "MiniMax Studio") })
            if (File.Exists(Path.Combine(path, "BUILD.json")) &&
                (File.Exists(Path.Combine(path, "MiniMax Studio.exe")) ||
                 (File.Exists(Path.Combine(path, "VERSION")) && File.Exists(Path.Combine(path, "bundle-manifest.json")) &&
                  File.Exists(Path.Combine(path, @"runtime\python\python.exe")))))
                return path;
        return null;
    }

    static string CurrentHash(string path) {
        if (!File.Exists(path)) return "-";
        using (var input = SafeCacheFile(path, FileAccess.Read, FileMode.Open)) return HashChecked(input);
    }

    static readonly Version RepairVersion = new Version(1,175);

    static string RegisteredLite() {
        if(!HasWizard() || Environment.GetEnvironmentVariable("MINIMAX_QA_WORK")!=null) return null;
        try {
            using(var key=Microsoft.Win32.Registry.CurrentUser.OpenSubKey(
                @"Software\Classes\Applications\MiniMax Studio.exe\shell\open\command")) {
                return RegisteredFolder(key==null ? null : key.GetValue("") as string);
            }
        } catch(Exception) { return null; }
    }

    static string RegisteredFolder(string command) {
        Match match=Regex.Match(command ?? "", "^\\s*\"([A-Za-z]:\\\\[^\"]+\\\\MiniMax Studio\\.exe)\"(?:\\s|$)",
                                RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);
        if(!match.Success) return null;
        string exe=Path.GetFullPath(match.Groups[1].Value);
        string root=Path.GetDirectoryName(exe);
        if(!File.Exists(Path.Combine(root,"bundle-manifest.json")) ||
           !File.Exists(Path.Combine(root,@"runtime\python\python.exe"))) return null;
        CheckInstalled(root);
        return root;
    }

    internal enum ExistingAction { Update, Shortcuts, Open }
    static ExistingAction CheckInstalled(string root) {
        var json = new System.Web.Script.Serialization.JavaScriptSerializer { MaxJsonLength=4*1024*1024 };
        var build = json.Deserialize<Dictionary<string,object>>(File.ReadAllText(Path.Combine(root,"BUILD.json")));
        object edition, version, sanitized;
        Version current, fileVersion;
        if (!build.TryGetValue("edition",out edition) || (edition as string)!="lite" ||
            !build.TryGetValue("public_sanitized",out sanitized) || !object.Equals(sanitized,true) ||
            !build.TryGetValue("version",out version) || !Version.TryParse(version as string,out current) ||
            !Version.TryParse(File.ReadAllText(Path.Combine(root,"VERSION")).Trim(),out fileVersion))
            throw new IOException(LabelFor("Выберите папку установленной MiniMax Studio Lite.",
                "Choose the folder containing your installed MiniMax Studio Lite."));
        bool missingLauncher = !File.Exists(Path.Combine(root, "MiniMax Studio.exe"));
        if (missingLauncher && (current >= RepairVersion || fileVersion >= RepairVersion))
            throw new IOException(LabelFor("Запускатель Studio отсутствует. Проверьте журнал защиты. Этот установщик не восстанавливает тот же или более новый выпуск.",
                "The Studio launcher is missing. Check your protection history. This installer cannot restore the same or a newer release."));
        if (current >= new Version(1,164) && current < RepairVersion && fileVersion <= RepairVersion &&
            (!missingLauncher || fileVersion < RepairVersion))
            return ExistingAction.Update;
        if (missingLauncher)
            throw new IOException(LabelFor("Запускатель Studio отсутствует. Проверьте журнал защиты. Эта установка не подходит для обновления этим мастером.",
                "The Studio launcher is missing. Check your protection history. This installation cannot be updated by this setup."));
        if (current == RepairVersion && fileVersion == current) return ExistingAction.Shortcuts;
        return ExistingAction.Open;
    }

    static string FinishSetup(string root, bool existing) {
        if (existing) {
            ExistingAction action = CheckInstalled(root);
            if (action == ExistingAction.Update) ApplyWizard(root,true);
            else {
                lock (stateLock) { CheckCancelled(); committed=true; }
                if (action == ExistingAction.Open)
                    return LabelFor("Запустите Studio. Она сама проверит обновления. Существующая установка сохранена.",
                        "Launch Studio to check for updates. Your installation is unchanged.");
            }
        }
        ShowStatus(LabelFor("Создаём ярлыки…","Creating shortcuts…"));
        if (InstallShortcuts(root))
            return LabelFor("Теперь MiniMax Studio можно открывать с рабочего стола или через меню «Пуск».",
                "Open MiniMax Studio from your desktop or the Start menu.");
        return LabelFor("Не удалось создать все ярлыки. Запустите Studio здесь или откройте MiniMax Studio.exe в папке ниже.",
            "Some shortcuts could not be created. Launch Studio here or open MiniMax Studio.exe in the folder below.");
    }

    static bool InstallShortcuts(string root) {
        // The interpreter is part of the fixed 1.164 base archive. Never run
        // an arbitrary helper found in a folder selected by the user.
        const string pythonHash="ef8f51028ac5329641985112f8efb1c2d4c47c86b8011ddf7e6fae21e2b4e5a1";
        var dirs=new List<SafeFileHandle>();
        try {
            string python=Path.Combine(root,@"runtime\python\python.exe");
            string script=Path.Combine(root,@"studio\desktop_shortcut.py");
            if (!HasWizard() || !File.Exists(python) || !File.Exists(script)) return false;
            HoldDirectories(Path.GetDirectoryName(python),dirs);
            HoldDirectories(Path.GetDirectoryName(script),dirs);
            using (var input=Assembly.GetExecutingAssembly().GetManifestResourceStream(WizardFor(root)))
            using (var zip=new ZipArchive(input,ZipArchiveMode.Read))
            using (var embedded=zip.GetEntry("studio/desktop_shortcut.py").Open())
            using (var helper=new FileStream(OpenSafe(script,ReadAccess,1,3,false),FileAccess.Read))
            using (var runtime=new FileStream(OpenSafe(python,ReadAccess,1,3,false),FileAccess.Read)) {
                if (HashChecked(helper)!=HashChecked(embedded) || HashChecked(runtime)!=pythonHash) return false;
                var start=new System.Diagnostics.ProcessStartInfo(python,@"-I -B studio\desktop_shortcut.py --install") {
                    WorkingDirectory=root, UseShellExecute=false, CreateNoWindow=true,
                    WindowStyle=System.Diagnostics.ProcessWindowStyle.Hidden
                };
                using (var process=System.Diagnostics.Process.Start(start)) {
                    if (process.WaitForExit(35000)) return process.ExitCode==0;
                    process.Kill();
                }
            }
        } catch (Exception) {
            // The application is already committed. Keep it usable if the
            // desktop is read-only, redirected, or unavailable.
        } finally { foreach (var dir in dirs) dir.Dispose(); }
        return false;
    }

    static void RequireClosed(string root) {
        string prefix=Path.GetFullPath(root).TrimEnd('\\')+"\\";
        foreach(string name in new [] {"MiniMax Studio","python","pythonw"}) {
            foreach(var process in System.Diagnostics.Process.GetProcessesByName(name)) using(process) {
                string path;
                try { path=process.MainModule.FileName; }
                catch(InvalidOperationException) { continue; }
                catch(System.ComponentModel.Win32Exception) { continue; }
                if(path.StartsWith(prefix,StringComparison.OrdinalIgnoreCase))
                    throw new IOException(LabelFor("Закройте Studio и дождитесь остановки движка. Затем повторите обновление.",
                        "Close Studio and wait for its engine to stop, then try again."));
            }
        }
    }

    static System.Threading.Mutex HoldUpdater(string root) {
        string normalized=Path.GetFullPath(root).TrimEnd('\\').ToLowerInvariant();
        string digest;
        using(var hash=System.Security.Cryptography.SHA256.Create())
            digest=BitConverter.ToString(hash.ComputeHash(Encoding.UTF8.GetBytes(normalized))).Replace("-","").ToLowerInvariant();
        bool created;
        var mutex=new System.Threading.Mutex(true,@"Local\MiniMaxStudioUpdate-"+digest,out created);
        if(created) return mutex;
        mutex.Dispose();
        throw new IOException(LabelFor("Studio уже устанавливает обновление. Дождитесь завершения.",
                                       "Studio is already updating. Wait for it to finish."));
    }

    static Dictionary<string,object> ReadObject(Stream stream) {
        const int limit=96*1024*1024;
        var json=new System.Web.Script.Serialization.JavaScriptSerializer { MaxJsonLength=limit };
        using(var reader=new StreamReader(stream,Encoding.UTF8))
            return json.Deserialize<Dictionary<string,object>>(reader.ReadToEnd());
    }

    // Patches write installation-specific timestamps and reorder manifest rows.
    // Accept those metadata files only when the entire unchanged inventory agrees.
    static Dictionary<string,string> Inventory(Stream input, HashSet<string> replaced) {
        var inventory=new Dictionary<string,string>(StringComparer.Ordinal);
        var seen=new HashSet<string>(StringComparer.Ordinal);
        foreach(object value in (System.Collections.IEnumerable)ReadObject(input)["files"]) {
            CheckCancelled();
            var row=(Dictionary<string,object>)value;
            string name=(string)row["path"];
            if(!seen.Add(name)) throw new InvalidDataException("Duplicate file in Studio manifest.");
            if(!replaced.Contains(name))
                inventory.Add(name,Convert.ToInt64(row["bytes"]).ToString()+":"+(string)row["sha256"]);
        }
        return inventory;
    }

    static void VerifyInventory(string root, ZipArchive zip, HashSet<string> replaced) {
        ShowStatus(LabelFor("Сверяем состав установки…","Checking installed files…"));
        Dictionary<string,string> local,expected;
        using(var f=SafeCacheFile(Path.Combine(root,"bundle-manifest.json"),FileAccess.Read,FileMode.Open))
            local=Inventory(f,replaced);
        using(var f=zip.GetEntry("bundle-manifest.json").Open()) expected=Inventory(f,replaced);
        bool same=local.Count==expected.Count;
        foreach(var item in expected) {
            string value;
            if(!local.TryGetValue(item.Key,out value) || value!=item.Value) { same=false; break; }
        }
        if(!same) throw new IOException(LabelFor("Состав этой установки отличается от выпуска Studio. Файлы сохранены.",
                                                "The installed files differ from this Studio release. Your files are unchanged."));
    }

    static string CheckPending(string root,List<SafeFileHandle> dirs) {
        string state=Path.Combine(root,@"runtime\auto-update");
        if(!Directory.Exists(state)) return null;
        HoldDirectories(state,dirs);
        if(File.Exists(Path.Combine(state,"transaction.json")))
            throw new IOException(LabelFor("Прервано предыдущее обновление. Запустите Studio для восстановления и закройте её.",
                                            "An update was interrupted. Start Studio to complete recovery, then close it."));
        string path=Path.Combine(state,"ready.json");
        if(!File.Exists(path)) return null;
        Dictionary<string,object> receipt;
        using(var f=SafeCacheFile(path,FileAccess.Read,FileMode.Open)) receipt=ReadObject(f);
        object value;
        Version version;
        if(!receipt.TryGetValue("version",out value) || !Version.TryParse(value as string,out version))
            throw new InvalidDataException(LabelFor("Не удалось определить версию подготовленного обновления Studio.",
                                                   "Cannot identify the pending Studio update."));
        return version<=RepairVersion ? path : null;
    }

    // Check everything before committing. Each replacement keeps its own rollback file.
    static void ApplyWizard(string root, bool existing) {
        if (!HasWizard()) throw new InvalidOperationException("Missing Lite update.");
        var dirs = new List<SafeFileHandle>();
        var guards = new List<FileStream>();
        var staged = new List<string[]>();
        var changed = new Stack<string[]>();
        var createdDirectories = new List<CreatedDirectory>();
        var heldTargetParents = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        bool succeeded = false;
        string id = ".wizard-" + Guid.NewGuid().ToString("N");
        System.Threading.Mutex mutex=null;
        string pending=null;
        bool missingLauncher=false;
        try {
            if(existing) {
                mutex=HoldUpdater(root);
                RequireClosed(root);
                if(CheckInstalled(root)!=ExistingAction.Update) throw new IOException("Studio version changed.");
                missingLauncher=!File.Exists(Path.Combine(root,"MiniMax Studio.exe"));
                pending=CheckPending(root,dirs);
            }
            foreach (string name in new [] { "", "studio", "frontend", "integrations", @"integrations\openclaw", @"integrations\openclaw\minimax-studio" }) {
                string folder = Path.Combine(root, name);
                if (!Directory.Exists(folder)) throw new IOException("Missing Lite folder: " + name);
                HoldDirectories(folder, dirs);
            }
            using (var input = Assembly.GetExecutingAssembly().GetManifestResourceStream(WizardFor(root)))
            using (var zip = new ZipArchive(input, ZipArchiveMode.Read)) {
                string[] lines;
                using (var reader = new StreamReader(zip.GetEntry("index").Open(), Encoding.UTF8))
                    lines = reader.ReadToEnd().Split(new [] {'\n'}, StringSplitOptions.RemoveEmptyEntries);
                if (lines.Length < 3 || !lines[lines.Length-1].StartsWith("BUILD.json ") ||
                    !lines[lines.Length-2].StartsWith("bundle-manifest.json ")) throw new InvalidDataException();
                var needed = new List<string[]>();
                var replaced=new HashSet<string>(StringComparer.Ordinal);
                bool compareInventory=false;
                for (int i=lines.Length-1; i>=0; --i) {
                    CheckCancelled();
                    int boundary = lines[i].LastIndexOf(' ');
                    int nameEnd = boundary > 0 ? lines[i].LastIndexOf(' ', boundary - 1) : -1;
                    if (nameEnd < 1) throw new InvalidDataException();
                    string[] row = {lines[i].Substring(0,nameEnd), lines[i].Substring(nameEnd+1,boundary-nameEnd-1), lines[i].Substring(boundary+1)};
                    if (!replaced.Add(row[0]) || !Regex.IsMatch(row[0], @"^(VERSION|DISTRIBUTION_VERSION|MiniMax Studio\.exe|ПЕРВЫЙ ЗАПУСК\.txt|studio/[a-z_][a-z_0-9]*\.py|studio/motion/(?:[a-z_][a-z_0-9]*\.py|README\.md|three_vendor/(?:[A-Za-z0-9_][A-Za-z0-9_.-]*/)*[A-Za-z0-9_][A-Za-z0-9_.-]*)|app\.py|agent\.py|engine_bootstrap\.py|frontend/[a-z0-9-]+\.(js|css)|frontend/(?:index|motion)\.html|frontend/API_CONTRACT\.md|frontend/setup-cat\.png|integrations/openclaw/minimax-studio/(SKILL|RUNTIME_GUIDE)\.md|BUILD\.json|bundle-manifest\.json)$"))
                        throw new InvalidDataException();
                    string target = Path.Combine(root, row[0].Replace('/', '\\'));
                    string parent = Path.GetDirectoryName(target);
                    if (heldTargetParents.Add(parent)) HoldDirectories(parent, dirs, createdDirectories);
                    string before = CurrentHash(target);
                    if(existing && row[0]=="MiniMax Studio.exe" && (before=="-")!=missingLauncher)
                        throw new IOException("Studio launcher changed during update.");
                    if (before == row[2]) continue;
                    bool missingKnownLauncher=existing && missingLauncher && row[0]=="MiniMax Studio.exe" && before=="-" && !Directory.Exists(target);
                    if (missingKnownLauncher) compareInventory=true;
                    if ((!missingKnownLauncher && Array.IndexOf(row[1].Split(','), before) < 0) || Directory.Exists(target)) {
                        if(existing && (row[0]=="BUILD.json" || row[0]=="bundle-manifest.json")) compareInventory=true;
                        else throw new IOException(LabelFor("Файл отличается от известных версий Studio. Сохраните свои изменения. Файл ",
                            "File differs from known Studio releases. Keep a copy of your changes. File ") + row[0]);
                    }
                    row[1] = before;
                    needed.Add(row);
                }
                if(existing && missingLauncher && !replaced.Contains("MiniMax Studio.exe"))
                    throw new InvalidDataException("The update does not contain the Studio launcher.");
                if(compareInventory) VerifyInventory(root,zip,replaced);
                if (existing) {
                    string python = Path.Combine(root, @"runtime\python");
                    if (!Directory.Exists(python)) throw new IOException("Missing Lite runtime.");
                    HoldDirectories(python, dirs);
                    try {
                        // Keep Python closed throughout the transaction, but release the
                        // executable probe before replacing the launcher itself.
                        if(!missingLauncher)
                            using(SafeCacheFile(Path.Combine(root,"MiniMax Studio.exe"),FileAccess.ReadWrite,FileMode.Open)) {}
                        foreach (string file in new [] { @"runtime\python\python.exe", @"runtime\python\pythonw.exe" })
                            guards.Add(SafeCacheFile(Path.Combine(root, file), FileAccess.ReadWrite, FileMode.Open));
                    } catch (Exception e) {
                        throw new IOException(LabelFor("Закройте Studio и повторите обновление. Проверьте доступ к папке.",
                            "Close Studio and retry. Check write access to the folder.") + "\n" + e.Message, e);
                    }
                }
                needed.Reverse();
                foreach (var row in needed) {
                    string target = Path.Combine(root, row[0].Replace('/', '\\'));
                    string temp = target + id;
                    using (var dest = SafeCacheFile(temp, FileAccess.Write, FileMode.CreateNew)) {
                        staged.Add(new [] {target, temp, row[1], row[2], temp + ".bak"});
                        using (var source = zip.GetEntry(row[0]).Open()) source.CopyTo(dest);
                        dest.Flush(true);
                    }
                    if (CurrentHash(temp) != row[2]) throw new InvalidDataException("Invalid Lite update.");
                }
            }
            if(existing) RequireClosed(root);
            if (existing) lock (stateLock) { CheckCancelled(); committing = true; }
            try {
                foreach (var row in staged) {
                    if (CurrentHash(row[0]) != row[2]) throw new IOException("File changed: " + row[0]);
                    if (row[2] == "-") File.Move(row[1], row[0]);
                    else File.Replace(row[1], row[0], row[4]);
                    changed.Push(row);
                    if (CurrentHash(row[0]) != row[3]) throw new IOException("Could not verify " + row[0]);
                }
                if(pending!=null) File.Move(pending,pending+id+".superseded");
                if (existing) lock (stateLock) committed = true;
            } catch {
                while (changed.Count != 0) {
                    var row = changed.Pop();
                    if (row[2] == "-") File.Delete(row[0]);
                    else File.Replace(row[4], row[0], null);
                }
                throw;
            } finally {
                if (existing) lock (stateLock) committing = false;
            }
            foreach (var row in changed) try { File.Delete(row[4]); } catch (IOException) {}
            succeeded = true;
        } finally {
            foreach (var row in staged) try { File.Delete(row[1]); } catch (IOException) {}
            foreach (var f in guards) f.Dispose();
            foreach (var d in dirs) d.Dispose();
            if (!succeeded) RemoveCreatedDirectories(createdDirectories);
            if(mutex!=null) { mutex.ReleaseMutex(); mutex.Dispose(); }
        }
    }
}
