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

internal static class Installer {
    static string LabelFor(string ru, string en) {
        return System.Globalization.CultureInfo.CurrentUICulture.TwoLetterISOLanguageName == "ru" ? ru : en;
    }

    static Form progress;
    static Label status;
    static void ShowStatus(string message) {
        if (status != null) { status.Text = message; status.Refresh(); Application.DoEvents(); }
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
    static FileStream VerifiedPart(string path, long size, string expected) {
        if (!File.Exists(path)) return null;
        var input = File.OpenRead(path);
        try {
            using (var h = SHA256.Create()) {
                if (input.Length == size && BitConverter.ToString(h.ComputeHash(input)).Replace("-", "").ToLowerInvariant() == expected) {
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
                req.UserAgent = "MiniMax-Studio-Installer";
                if (offset > 0) req.AddRange(offset);
                using (var reply = (HttpWebResponse)req.GetResponse()) {
                    if (reply.ResponseUri.Scheme != Uri.UriSchemeHttps) throw new InvalidDataException("HTTPS required.");
                    if (reply.StatusCode == HttpStatusCode.OK) offset = 0;
                    else if (reply.StatusCode != HttpStatusCode.PartialContent ||
                             !(reply.Headers["Content-Range"] ?? "").StartsWith("bytes " + offset + "-", StringComparison.Ordinal))
                        throw new InvalidDataException("Unexpected range for " + name);
                    using (var input = reply.GetResponseStream())
                    using (var output = new FileStream(target, offset == 0 ? FileMode.Create : FileMode.Append, FileAccess.Write)) {
                        var buffer = new byte[262144];
                        int n, last = -1;
                        while ((n = input.Read(buffer, 0, buffer.Length)) > 0) {
                            if (output.Length + n > size) throw new InvalidDataException("Unexpected size for " + name);
                            output.Write(buffer, 0, n);
                            int pct = (int)(100L * output.Length / size);
                            if (pct != last) { ShowStatus(name + "   " + pct + "%"); last = pct; }
                        }
                    }
                }
                found = VerifiedPart(target, size, expected);
                if (found != null) return found;
                throw new IOException("Incomplete or damaged file: " + name);
            } catch (Exception e) {
                if (attempt == 2 || (!(e is WebException) && !(e is IOException)))
                    throw new IOException(LabelFor("Не удалось получить ", "Could not download ") + name +
                        LabelFor(". Повторите установку или положите части выпуска рядом с установщиком. ",
                                 ". Retry setup or put the release parts next to the installer. ") + e.Message, e);
                System.Threading.Thread.Sleep(800 * (attempt + 1));
            }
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
            string zip = Path.Combine(stage, "package.zip");
            using (var output = new FileStream(zip, FileMode.CreateNew, FileAccess.Write)) {
                for (int i = 0; i < parts.Count; ++i) {
                    ShowStatus(String.Format(LabelFor("Загрузка и проверка: часть {0} из {1}...", "Downloading and checking part {0} of {1}…"), i + 1, parts.Count));
                    var part = (Dictionary<string, object>)parts[i];
                    string name = (string)part["name"];
                    if (name != String.Format("lite.zip.part{0:D4}", i + 1)) throw new Exception("Invalid part name or order.");
                    long size = Convert.ToInt64(part["bytes"]);
                    string expected = (string)part["sha256"];
                    if (size <= 0 || size >= 2147483648L || !Regex.IsMatch(expected, @"^[0-9a-f]{64}$")) throw new Exception("Invalid part metadata.");
                    using (var input = Part(manifestUri, stage, name, size, expected)) input.CopyTo(output);
                    string temporary = Path.Combine(stage, name);
                    if (File.Exists(temporary)) File.Delete(temporary);
                }
            }
            ShowStatus(LabelFor("Распаковка Studio. Это может занять несколько минут...", "Extracting Studio. This may take several minutes…"));
            string app = Path.Combine(stage, "app"); Directory.CreateDirectory(app);
            string prefix = Path.GetFullPath(app).TrimEnd(Path.DirectorySeparatorChar) + Path.DirectorySeparatorChar;
            var names = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            using (var archive = ZipFile.OpenRead(zip)) foreach (var entry in archive.Entries) {
                string name = entry.FullName.Replace('/', Path.DirectorySeparatorChar);
                if (name.IndexOf(':') >= 0 || Path.IsPathRooted(name)) throw new Exception("Unsafe archive path.");
                string path = Path.GetFullPath(Path.Combine(app, name));
                if (!path.StartsWith(prefix, StringComparison.OrdinalIgnoreCase) || !names.Add(path)) throw new Exception("Unsafe or duplicate archive path.");
                path = LongPath(path);
                if (name.EndsWith("\\")) { Directory.CreateDirectory(path); continue; }
                Directory.CreateDirectory(Path.GetDirectoryName(path));
                using (var src = entry.Open()) using (var dst = new FileStream(path, FileMode.CreateNew, FileAccess.Write)) src.CopyTo(dst);
            }
            File.Delete(zip);
            // Directory.Move is the commit point; it fails if another copy appears meanwhile.
            ComponentTerms.Save(app);
            // A newly extracted file can still have an open Windows handle. Never merge or overwrite.
            for (int attempt = 0; ; attempt++) {
                try { Directory.Move(app, final); break; }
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
    [STAThread] static int Main(string[] args) {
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
                using (var dialog = new FolderBrowserDialog()) {
                    dialog.Description = LabelFor("Выберите расположение для установки. Будет создана новая папка MiniMax Studio.", "Choose where to install Studio. Setup will create a new MiniMax Studio folder.");
                    dialog.ShowNewFolderButton = true;
                    if (dialog.ShowDialog() != DialogResult.OK) return 1;
                    parent = dialog.SelectedPath;
                }
            }
            if (!automatic) {
                progress = new Form(); progress.Text = LabelFor("Установка MiniMax Studio", "Install MiniMax Studio"); progress.Width = 520; progress.Height = 120;
                progress.StartPosition = FormStartPosition.CenterScreen; progress.ControlBox = false;
                status = new Label(); status.Dock = DockStyle.Fill; status.TextAlign = System.Drawing.ContentAlignment.MiddleCenter;
                progress.Controls.Add(status); progress.Show();
            }
            ServicePointManager.SecurityProtocol = SecurityProtocolType.Tls12;
            Install(manifest, parent, manifestHash);
            // Both interactive and unattended entry points require explicit
            // consent above. A raw archive never includes this local receipt.
            string settings = Directory.CreateDirectory(Path.Combine(parent, "MiniMax Studio", "data", "private")).FullName;
            File.WriteAllText(Path.Combine(settings, "h3-terms-v1.accepted"), "h3-2026-08-02-v1");
            if (progress != null) progress.Close();
            if (!automatic) MessageBox.Show(LabelFor("Установка завершена. Откройте папку MiniMax Studio и запустите MiniMax Studio.exe.", "Installation complete. Open the MiniMax Studio folder and run MiniMax Studio.exe."), "MiniMax Studio");
            return 0;
        } catch (Exception ex) {
            if (progress != null) progress.Close();
            if (!automatic) MessageBox.Show(ex.Message, "MiniMax Studio: installation failed", MessageBoxButtons.OK, MessageBoxIcon.Error);
            else File.WriteAllText(Path.Combine(testLocal ? args[2] : args[1], "installer-test-error.txt"), ex.ToString());
            return 1;
        }
    }
}




