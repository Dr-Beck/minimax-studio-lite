using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Threading;

internal static partial class Installer {
    // The contiguous part remains compatible with earlier installers. A block
    // file always starts at an absolute multiple of BlockSize, even after a crash.
    sealed class Transfer {
#if TRANSFER_TEST && !FULL_BLOCKS
        internal const int BlockSize = 128 * 1024;
#else
        internal const int BlockSize = 8 * 1024 * 1024;
#endif
        const int MaxStreams = 16;
        readonly Uri origin;
        readonly string target;
        readonly long size;
        readonly object gate = new object();
        readonly HashSet<HttpWebRequest> active = new HashSet<HttpWebRequest>();
        readonly HashSet<ServicePoint> points = new HashSet<ServicePoint>();
        readonly NetworkPath network = installNetwork ?? new NetworkPath();
        readonly Queue<int> jobs = new Queue<int>();
        Uri endpoint;
        string group;
        volatile bool stop, serial;
        bool restart, rangesKnown;
        Exception error;
        int running;
        long fastest;
        internal Transfer(Uri url,string file,long length) { origin=url;target=file;size=length; }
        static string Block(string file,int i) { return file+".block-"+i.ToString(System.Globalization.CultureInfo.InvariantCulture); }
        internal static void ClearBlocks(string file,long length) {
            for(int i=0;(long)i*BlockSize<length;i++) DeleteCacheFile(Block(file,i));
        }
        long Start(int i) { return (long)i*BlockSize; }
        long End(int i) { return Math.Min(size,Start(i)+BlockSize); }
        static void CopyBytes(Stream src,Stream dst,long count) {
            var buf=copyBuffer ?? (copyBuffer=new byte[262144]);
            while(count>0) {
                CheckCancelled();
                int n=src.Read(buf,0,(int)Math.Min(buf.Length,count));
                if(n==0) throw new EndOfStreamException();
                dst.Write(buf,0,n);count-=n;
            }
        }
        void Prepare() {
            jobs.Clear();
            long have;
            using(var prefix=SafeCacheFile(target,FileAccess.ReadWrite,FileMode.OpenOrCreate)) {
                // A complete file got here only if it failed SHA-256.
                if(prefix.Length>=size) { prefix.SetLength(0);ClearBlocks(target,size); }
                have=prefix.Length;
                if(serial) jobs.Enqueue(-1);
                else for(int i=0;Start(i)<size;i++) {
                    CheckCancelled();
                    if(prefix.Length>=End(i)) continue;
                    string path=Block(target,i);
                    long overlap=Math.Max(0,prefix.Length-Start(i));
                    long length=0;
                    if(overlap>0 || File.Exists(path)) {
                        using(var f=SafeCacheFile(path,FileAccess.ReadWrite,FileMode.OpenOrCreate)) {
                            if(f.Length>End(i)-Start(i)) f.SetLength(0);
                            if(f.Length<overlap) {
                                prefix.Position=Start(i);f.Position=0;CopyBytes(prefix,f,overlap);
                            }
                            length=f.Length;
                        }
                    }
                    have+=length-overlap;
                    if(length<End(i)-Start(i)) jobs.Enqueue(i);
                }
            }
            lock(stateLock) {
                downloadCurrent=have;resumed=have>0;cacheSaved|=have>0;downloading=jobs.Count!=0;
                lastBytes=networkBytes;lastSample=DateTime.UtcNow;smoothedSpeed=0;steadySamples=0;
            }
        }
        void Merge() {
            ShowStatus(LabelFor("Собираем скачанные фрагменты…","Joining downloaded blocks…"));
            using(var prefix=SafeCacheFile(target,FileAccess.ReadWrite,FileMode.Open)) {
                for(int i=0;Start(i)<size;i++) {
                    CheckCancelled();
                    string path=Block(target,i);
                    if(prefix.Length<End(i)) {
                        using(var block=SafeCacheFile(path,FileAccess.Read,FileMode.Open)) {
                            if(block.Length!=End(i)-Start(i)) throw new InvalidDataException("Incomplete block");
                            block.Position=prefix.Length-Start(i);prefix.Position=prefix.Length;
                            CopyBytes(block,prefix,End(i)-prefix.Length);
                        }
                        prefix.Flush();
                    }
                    DeleteCacheFile(path);
                }
            }
        }
        internal void Stop() {
            HttpWebRequest[] pending;
            lock(gate) { stop=true;pending=new List<HttpWebRequest>(active).ToArray();Monitor.PulseAll(gate); }
            foreach(var r in pending) try { r.Abort(); } catch(WebException) {}
        }
        void Check() { CheckCancelled();if(stop) throw new OperationCanceledException(); }
        static bool Allowed(Uri uri) {
#if TRANSFER_TEST
            if(uri.IsLoopback && uri.Scheme=="http") return true;
#endif
            return uri.Scheme==Uri.UriSchemeHttps && String.IsNullOrEmpty(uri.UserInfo);
        }
        sealed class NoRanges : Exception {}
        sealed class RemoteError : IOException {
            internal readonly int Code,Delay;
            internal RemoteError(int code,int delay):base("HTTP "+code) { Code=code;Delay=delay; }
        }
        sealed class SlowStream : Exception {}
        // Compare a rolling six-second window, so a fast start cannot conceal
        // a slow tail. Retain the reference after the other workers finish.
        sealed class Pace {
            readonly Stopwatch clock=Stopwatch.StartNew();
            readonly List<KeyValuePair<long,long>> samples=new List<KeyValuePair<long,long>>();
            long last;
            internal Pace(long offset) { samples.Add(new KeyValuePair<long,long>(0,offset)); }
            internal void Record(Transfer owner,long pos,long end,int cooldown) {
                long now=clock.ElapsedMilliseconds;
                if(now-last<900 && pos<end) return;
                last=now;
                while(samples.Count>1 && samples[1].Key<=now-6000) samples.RemoveAt(0);
                var first=samples[0];
                samples.Add(new KeyValuePair<long,long>(now,pos));
                long elapsed=now-first.Key,bytes=pos-first.Value;
                if(elapsed<200 && bytes<1048576) return;
                elapsed=Math.Max(200,elapsed);
                long rate=bytes*1000/elapsed;
                lock(owner.gate) {
                    if(bytes>=65536) owner.fastest=Math.Max(owner.fastest,rate);
                    if(now>=cooldown*1000L && elapsed>=5500 && rate*5<owner.fastest && end-pos>rate*3)
                        throw new SlowStream();
                }
            }
        }
        void Receive(int index,FileStream file,bool reconnect,int cooldown) {
            long first=serial ? file.Length : Start(index)+file.Length;
            long end=serial ? size : End(index);
            Uri url;lock(gate) url=endpoint ?? origin;
            for(int hop=0;hop<7;hop++) {
                Check();
                if(!Allowed(url)) throw new InvalidDataException("HTTPS required");
                var req=(HttpWebRequest)WebRequest.Create(url);
                req.AllowAutoRedirect=false;req.UserAgent="MiniMax-Studio-Installer";
                req.Timeout=15000;req.ReadWriteTimeout=10000;req.ConnectionGroupName=reconnect ? Guid.NewGuid().ToString("N") : group;
                if(reconnect) req.KeepAlive=false;
                if(!serial) req.AddRange(first,end-1);
                // Serial fallback is used only on servers that ignore or reject ranges.
                var point=req.ServicePoint;
                point.ConnectionLimit=MaxStreams;
                point.BindIPEndPointDelegate=network.Binder(req);
                lock(gate) { Check();points.Add(point);active.Add(req); }
                try {
                    HttpWebResponse reply;
                    try { reply=(HttpWebResponse)req.GetResponse(); }
                    catch(WebException e) {
                        using(var bad=e.Response as HttpWebResponse) {
                            if(bad==null) throw;
                            int wait;Int32.TryParse(bad.Headers["Retry-After"],out wait);
                            if((int)bad.StatusCode==416 && !serial) throw new NoRanges();
                            throw new RemoteError((int)bad.StatusCode,Math.Max(0,Math.Min(120,wait)));
                        }
                    }
                    using(reply) {
                        int status=(int)reply.StatusCode;
                        if(status==301 || status==302 || status==303 || status==307 || status==308) {
                            url=new Uri(url,reply.Headers["Location"]);continue;
                        }
                        if(!serial && status==200) throw new NoRanges();
                        string range="bytes "+first+"-"+(end-1)+"/"+size;
                        if((serial && status!=200) || (!serial && (status!=206 ||
                           !String.Equals(reply.Headers["Content-Range"],range,StringComparison.OrdinalIgnoreCase))) ||
                           (reply.ContentLength>=0 && reply.ContentLength!=(serial ? size : end-first)) ||
                           !String.IsNullOrEmpty(reply.ContentEncoding) && reply.ContentEncoding!="identity")
                            throw new InvalidDataException("Unexpected response range or size");
                        lock(gate) { Check();endpoint=url;rangesKnown=true;Monitor.PulseAll(gate); }
                        if(serial) { file.SetLength(0);first=0;lock(stateLock) downloadCurrent=0; }
                        file.Position=file.Length;
                        var buffer=copyBuffer ?? (copyBuffer=new byte[262144]);
                        var pace=new Pace(first);
                        using(var input=reply.GetResponseStream()) {
                            while(first<end) {
                                Check();
                                int n=input.Read(buffer,0,(int)Math.Min(buffer.Length,end-first));
                                if(n==0) throw new EndOfStreamException();
                                file.Write(buffer,0,n);first+=n;
                                lock(stateLock) { downloadCurrent+=n;networkBytes+=n;cacheSaved=true; }
                                if(!serial) pace.Record(this,first,end,cooldown);
                            }
                        }
                        return;
                    }
                } finally {
                    lock(gate) active.Remove(req);
                    if(reconnect) point.CloseConnectionGroup(req.ConnectionGroupName);
                }
            }
            throw new InvalidDataException("Too many redirects");
        }
        void Download(int i) {
            using(var f=SafeCacheFile(serial ? target : Block(target,i),FileAccess.ReadWrite,FileMode.OpenOrCreate)) {
                int failures=0,cooldown=6;bool reconnect=false;
                for(;;) {
                    Check();
                    long before=f.Length;
                    try { Receive(i,f,reconnect,cooldown);return; }
                    catch(SlowStream) {
                        Check();
                        reconnect=true;
                        cooldown=Math.Min(60,cooldown*2);
                        continue;
                    }
                    catch(Exception ex) {
                        Check();
                        var remote=ex as RemoteError;
                        if(remote!=null && remote.Code==404)
                            throw new IOException(LabelFor("Файлы выпуска временно недоступны (404).","Release files are temporarily unavailable (404)."),ex);
                        if(!(ex is WebException) && !(ex is IOException)) throw;
                        if((ex.HResult & 65535)==112 || (ex.HResult & 65535)==39)
                            throw new IOException(LabelFor("Недостаточно места. Освободите место и продолжите установку.","Not enough disk space. Free some space and resume setup."),ex);
                        reconnect=true;
                        if(!serial && f.Length>before) failures=0;
                        if(++failures>6) throw new IOException(LabelFor("Соединение прервалось. Нажмите «Продолжить установку». ","Connection interrupted. Select Resume setup. ")+ex.Message,ex);
                        lock(gate) endpoint=null; // Renew expired signed URLs from the original release.
                        int seconds=Math.Max(Math.Min(12,1<<(failures-1)),remote==null ? 0 : remote.Delay);
                        lock(stateLock) routeNotice=LabelFor(" · Повторяем…"," · Retrying…");
                        for(int n=0;n<seconds*10;n++) { Check();Thread.Sleep(100); }
                        lock(stateLock) routeNotice="";
                    }
                }
            }
        }
        void Worker() {
            try {
                for(;;) {
                    int index;
                    lock(gate) {
                        if(stop || jobs.Count==0) return;
                        index=jobs.Dequeue();
                    }
                    lock(stateLock) ++streamCount;
                    try { Download(index); }
                    finally { lock(stateLock) --streamCount; }
                }
            } catch(Exception ex) {
                lock(gate) {
                    if(!stop && error==null && !restart) error=ex;
                }
                Stop();
            } finally { lock(gate) { --running;Monitor.PulseAll(gate); } }
        }
        void StartWorker() {
            var t=new Thread(Worker) { IsBackground=true,Name="Lite download" };
            ++running;
            try { t.Start(); } catch { --running;throw; }
        }
        void Batch() {
            group="Lite-"+Guid.NewGuid().ToString("N");
            lock(gate) { CheckCancelled();stop=false;error=null;restart=false;rangesKnown=false;endpoint=null; }
            Prepare();
            if(jobs.Count==0) return;
            int workers=Math.Min(MaxStreams,jobs.Count),started=1;
            try {
                lock(gate) StartWorker();
                for(;;) {
                    lock(gate) {
                        if(running==0) break;
                        if(rangesKnown && !stop) while(started<workers) { StartWorker();++started; }
                        Monitor.Wait(gate,400);
                    }
                    CheckCancelled();
                    if(network.Refresh()) {
                        lock(gate) { if(running==0 || error!=null) break;restart=true; }
                        Stop();break;
                    }
                }
            } finally {
                Stop();
                lock(gate) while(running!=0) Monitor.Wait(gate);
                foreach(var point in points) point.CloseConnectionGroup(group);
                points.Clear();
                lock(stateLock) downloading=false;
            }
            CheckCancelled();
        }
        internal void Run() {
            network.Begin();
            for(;;) {
                Batch();
                if(restart) continue;
                if(error is NoRanges && !serial) { serial=true;continue; }
                if(error!=null) throw error;
                if(!serial) Merge();
                return;
            }
        }
    }
}
