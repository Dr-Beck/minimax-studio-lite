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
            if (File.Exists(Path.Combine(path, "BUILD.json")) && File.Exists(Path.Combine(path, "MiniMax Studio.exe")))
                return path;
        return null;
    }

    static string CurrentHash(string path) {
        if (!File.Exists(path)) return "-";
        using (var input = SafeCacheFile(path, FileAccess.Read, FileMode.Open)) return HashChecked(input);
    }

    // Only the exact original Lite or a partially applied copy is eligible.
    // Check everything before committing. Each replacement keeps its own rollback file.
    static void ApplyWizard(string root, bool existing) {
        if (!HasWizard()) throw new InvalidOperationException("Missing Lite update.");
        var dirs = new List<SafeFileHandle>();
        var guards = new List<FileStream>();
        var staged = new List<string[]>();
        var changed = new Stack<string[]>();
        string id = ".wizard-" + Guid.NewGuid().ToString("N");
        try {
            foreach (string name in new [] { "", "studio", "frontend" }) {
                string folder = Path.Combine(root, name);
                if (!Directory.Exists(folder)) throw new IOException("Missing Lite folder: " + name);
                HoldDirectories(folder, dirs);
            }
            using (var input = Assembly.GetExecutingAssembly().GetManifestResourceStream("wizard.zip"))
            using (var zip = new ZipArchive(input, ZipArchiveMode.Read)) {
                string[] lines;
                using (var reader = new StreamReader(zip.GetEntry("index").Open(), Encoding.UTF8))
                    lines = reader.ReadToEnd().Split(new [] {'\n'}, StringSplitOptions.RemoveEmptyEntries);
                if (lines.Length < 3 || !lines[lines.Length-1].StartsWith("BUILD.json ") ||
                    !lines[lines.Length-2].StartsWith("bundle-manifest.json ")) throw new InvalidDataException();
                var needed = new List<string[]>();
                for (int i=lines.Length-1; i>=0; --i) {
                    CheckCancelled();
                    int boundary = lines[i].LastIndexOf(' ');
                    int nameEnd = boundary > 0 ? lines[i].LastIndexOf(' ', boundary - 1) : -1;
                    if (nameEnd < 1) throw new InvalidDataException();
                    string[] row = {lines[i].Substring(0,nameEnd), lines[i].Substring(nameEnd+1,boundary-nameEnd-1), lines[i].Substring(boundary+1)};
                    if (row.Length != 3 || !Regex.IsMatch(row[0], @"^(ПЕРВЫЙ ЗАПУСК\.txt|studio/[a-z_]+\.py|app\.py|frontend/h3-models\.js|frontend/setup-(wizard\.js|guided\.css|cat\.png)|BUILD\.json|bundle-manifest\.json)$"))
                        throw new InvalidDataException();
                    string target = Path.Combine(root, row[0].Replace('/', '\\'));
                    string before = CurrentHash(target);
                    if (before == row[2]) continue;
                    if (Array.IndexOf(row[1].Split(','), before) < 0 || Directory.Exists(target))
                        throw new IOException(LabelFor("Обновление подходит только для исходной Lite 1.164. Отличается файл ",
                            "This update requires the original Lite 1.164. Different file: ") + row[0]);
                    row[1] = before;
                    needed.Add(row);
                }
                if (existing) {
                    string python = Path.Combine(root, @"runtime\python");
                    if (!Directory.Exists(python)) throw new IOException("Missing Lite runtime.");
                    HoldDirectories(python, dirs);
                    try {
                        foreach (string file in new [] { "MiniMax Studio.exe", @"runtime\python\python.exe", @"runtime\python\pythonw.exe" })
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
            if (existing) lock (stateLock) { CheckCancelled(); committing = true; }
            try {
                foreach (var row in staged) {
                    if (CurrentHash(row[0]) != row[2]) throw new IOException("File changed: " + row[0]);
                    if (row[2] == "-") File.Move(row[1], row[0]);
                    else File.Replace(row[1], row[0], row[4]);
                    changed.Push(row);
                    if (CurrentHash(row[0]) != row[3]) throw new IOException("Could not verify " + row[0]);
                }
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
        } finally {
            foreach (var row in staged) try { File.Delete(row[1]); } catch (IOException) {}
            foreach (var f in guards) f.Dispose();
            foreach (var d in dirs) d.Dispose();
        }
    }
}
