using System;
using System.IO;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;

// A per-user bookmark is independent of the EXE name and download directory.
// Never trust it for file operations. Install reopens the cache under its lock.
internal static partial class Installer {
    sealed class Bookmark {
        internal string Parent;
        internal bool Accepted;
        static string FileName(string hash) {
            string qa=Environment.GetEnvironmentVariable("MINIMAX_QA_WORK");
            string home=String.IsNullOrEmpty(qa) ? Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData) : qa;
            return Path.Combine(home,"MiniMaxStudio","Setup",hash+".txt");
        }
        static string Terms() {
            var data=new StringBuilder("component-terms-v1");
            foreach(string name in ComponentTerms.Files)
                using(var s=Assembly.GetExecutingAssembly().GetManifestResourceStream(name))
                using(var h=SHA256.Create()) data.Append(Convert.ToBase64String(h.ComputeHash(s)));
            return data.ToString();
        }
        internal static void Remember(string parent,string hash) {
            try {
                string file=FileName(hash);
                Directory.CreateDirectory(Path.GetDirectoryName(file));
                string temp=Path.Combine(Path.GetDirectoryName(file),Guid.NewGuid().ToString("N")+".tmp");
                using(var s=new FileStream(temp,FileMode.CreateNew,FileAccess.Write,FileShare.None))
                using(var w=new StreamWriter(s,Encoding.UTF8)) { w.WriteLine(parent);w.WriteLine(Terms()); }
                // Windows may briefly hold the last bookmark open. Keep the old
                // path intact until the replacement succeeds.
                try {
                    for(int attempt=0;;attempt++) {
                        try {
                            if(File.Exists(file)) File.Replace(temp,file,null);
                            else File.Move(temp,file);
                            return;
                        } catch(IOException) {
                            if(attempt==4) throw;
                            System.Threading.Thread.Sleep(50 << attempt);
                        }
                    }
                } finally { if(File.Exists(temp)) File.Delete(temp); }
            } catch(Exception) { /* An unwritable profile must not prevent installation. */ }
        }
        internal static void Forget(string parent,string hash) {
            try {
                string file=FileName(hash);
                if(String.Equals(File.ReadAllLines(file)[0],parent,StringComparison.OrdinalIgnoreCase)) File.Delete(file);
            } catch(Exception) {}
        }
        internal static long Saved(string parent,string hash) {
            try {
                if(String.IsNullOrEmpty(parent) || !Regex.IsMatch(parent,@"^[A-Za-z]:[\\/]")) return -1;
                string cache=Path.Combine(parent,".minimax-download-"+hash);
                if(!Directory.Exists(cache) || Directory.Exists(Path.Combine(parent,"MiniMax Studio")) ||
                    (File.GetAttributes(cache)&FileAttributes.ReparsePoint)!=0) return -1;
                string marker=Path.Combine(cache,"owner.txt");
                if(new FileInfo(marker).Length>128 || File.ReadAllText(marker)!="MiniMax Studio installer cache v1 "+hash) return -1;
                long total=0;
                foreach(var file in new DirectoryInfo(cache).GetFiles("lite*.zip.part*")) {
                    var m=Regex.Match(file.Name,@"^(lite(?:-cu128)?\.zip\.part[0-9]{4,})(?:\.block-([0-9]+))?$");
                    if(!m.Success || (file.Attributes&FileAttributes.ReparsePoint)!=0) continue;
                    long overlap=0;
                    if(m.Groups[2].Success) {
                        var prefix=new FileInfo(Path.Combine(cache,m.Groups[1].Value));
                        if(prefix.Exists) overlap=Math.Max(0,prefix.Length-Int64.Parse(m.Groups[2].Value)*Transfer.BlockSize);
                    }
                    total+=Math.Max(0,file.Length-overlap);
                }
                return total;
            } catch(Exception) { return -1; }
        }
        internal static Bookmark Find(string hash) {
            try {
                string file=FileName(hash);
                if(File.Exists(file) && new FileInfo(file).Length<131072) {
                    string[] lines=File.ReadAllLines(file);
                    if(lines.Length==2 && Saved(lines[0],hash)>=0)
                        return new Bookmark { Parent=lines[0],Accepted=lines[1]==Terms() };
                }
            } catch(Exception) {}
            // Legacy setup had no bookmark. Only check known locations, never crawl disks.
            try {
                string here=Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location);
                if(Saved(here,hash)>=0) return new Bookmark { Parent=here };
                if(!String.IsNullOrEmpty(Environment.GetEnvironmentVariable("MINIMAX_QA_WORK"))) return null;
                Bookmark best=null;long most=-1;
                foreach(var drive in DriveInfo.GetDrives()) if(drive.DriveType==DriveType.Fixed) {
                    long n=Saved(drive.Name,hash);
                    if(n>most) { most=n;best=new Bookmark { Parent=drive.Name }; }
                }
                return best;
            } catch(Exception) { return null; }
        }
    }
}
