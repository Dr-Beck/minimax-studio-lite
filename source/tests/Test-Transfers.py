"""Windows integration tests. Only this test build allows HTTP on loopback."""
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import hashlib, os, re, subprocess, sys, tempfile, threading, time

HERE = Path(__file__).resolve().parent
SRC = HERE.parent / 'integrations/release-installer'
full_tail = '--tail-100k' in sys.argv
block = 8388608 if full_tail else 131072
DATA = bytes(range(256)) * (block*16//256) if full_tail else bytes(range(251)) * 20000
SHA = hashlib.sha256(DATA).hexdigest()
lock = threading.Lock()
active = peak = 0
requests = []
fault = False

class Server(ThreadingHTTPServer):
    request_queue_size = 64

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        global active, peak, fault
        mode = self.path.split('/')[1]
        if self.path.endswith('/payload'):
            self.send_response(302)
            self.send_header('Location', '/' + mode + '/data')
            self.end_headers()
            return
        header = self.headers.get('Range')
        start, end = map(int, re.fullmatch(r'bytes=(\d+)-(\d+)', header).groups()) if header else (0,len(DATA)-1)
        with lock:
            once = not fault
            fault = True
            requests.append((start,end))
            slow=mode=='tail' and start<block and sum(a<block for a,b in requests)<=2
            active += 1
            peak = max(peak,active)
        try:
            if mode == 'missing':
                return self.send_error(404)
            if mode == 'throttle' and once:
                return self.send_error(429)
            if mode == 'ignore' or not header:
                self.send_response(200)
                start,end = 0,len(DATA)-1
            else:
                self.send_response(206)
                self.send_header('Content-Range',f'bytes {start+int(mode=="wrong")}-{end}/{len(DATA)}')
            self.send_header('Content-Length',str(end-start+1))
            self.end_headers()
            data = DATA[start:end+1]
            if mode == 'corrupt' and once:
                data = bytes([data[0]^1])+data[1:]
            if mode == 'drop' and once:
                data = data[:25000]
            step=(10000 if slow else 131072) if full_tail else (1024 if slow else 8192)
            for i in range(0,len(data),step):
                self.wfile.write(data[i:i+step])
                if mode=='stall' and once and i==0:
                    time.sleep(14)
                elif slow:
                    time.sleep(.1 if full_tail else .35)
                elif mode=='switch' and i+step<len(data):
                    time.sleep(.09)
                elif i+step<len(data) and mode in ('switch','cancel','parallel','tail'):
                    time.sleep(.025)
        except (ConnectionError,OSError):
            pass
        finally:
            with lock:
                active -= 1

HARNESS = r'''
using System;
using System.IO;
using System.Threading;
internal static partial class Installer {
    static int MainTest(string[] a) {
        var uri=new Uri(a[0]); string mode=a[4];
        if(mode=="switch" || mode=="cancel") {
            var control=new Thread(delegate() {
                while(true) {
                    lock(stateLock) if(networkBytes>450000) break;
                    Thread.Sleep(10);
                }
                if(mode=="switch") NetworkPath.TestGeneration++;
                else CancelInstall();
            });
            control.IsBackground=true;control.Start();
        }
        try {
            using(var f=Part(uri,a[1],"payload",Int64.Parse(a[2]),a[3])) {
                if(f.Position!=0 || HashChecked(f)!=a[3]) return 2;
            }
            Console.WriteLine(networkBytes);return 0;
        } catch(OperationCanceledException) { return 3; }
          catch(Exception e) { Console.Error.WriteLine(e);return 4; }
    }
    internal static int RunTest(string[] a) { return MainTest(a); }
}
class Test { static int Main(string[] args) { return Installer.RunTest(args); } }
'''

def run():
    global peak, fault
    with tempfile.TemporaryDirectory(dir=HERE) as td, Server(('127.0.0.1',0),Handler) as server:
        threading.Thread(target=server.serve_forever,daemon=True).start()
        tmp=Path(td)
        (tmp/'Harness.cs').write_text(HARNESS,encoding='utf8')
        csc=Path(os.environ['WINDIR'])/'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
        define='/define:TRANSFER_TEST'+(';FULL_BLOCKS' if full_tail else '')
        subprocess.run([csc,'/nologo','/codepage:65001',define,'/main:Test','/out:Test.exe',
            '/r:System.Web.Extensions.dll','/r:System.IO.Compression.dll','/r:System.IO.Compression.FileSystem.dll',
            tmp/'Harness.cs',*SRC.glob('*.cs')],cwd=tmp,check=True)
        def fetch(mode,folder=None,expected=0):
            global peak, fault
            folder=tmp/(folder or mode)
            folder.mkdir(exist_ok=True)
            with lock:
                requests.clear()
                peak=0
                fault=False
            uri=f'http://127.0.0.1:{server.server_port}/{mode}/manifest'
            p=subprocess.run([tmp/'Test.exe',uri,folder,str(len(DATA)),SHA,mode],capture_output=True,timeout=55)
            assert p.returncode==expected,(mode,p.returncode,p.stderr[-900:])
            print(mode,'peak',peak,'requests',len(requests),'received',p.stdout.strip(),flush=True)
            if not expected:
                assert (folder/'payload').read_bytes()==DATA
                assert not list(folder.glob('*.block-*'))
                return int(p.stdout)
        if full_tail:
            start=time.monotonic()
            assert fetch('tail')==len(DATA)
            offsets=[a for a,b in requests if a<block]
            assert peak>=16 and len(requests)==18 and len(offsets)==3 and 0==offsets[0]<offsets[1]<offsets[2]
            assert all(a<block for a,b in requests[-2:])
            print('100 kB/s tail retries',offsets,'elapsed',round(time.monotonic()-start,1),'SHA-256 OK')
            server.shutdown()
            return
        assert fetch('parallel')==len(DATA) and peak==16
        assert fetch('cached','parallel')==0 and not requests
        (tmp/'legacy').mkdir()
        (tmp/'legacy/payload').write_bytes(DATA[:300123])
        assert fetch('legacy')==len(DATA)-300123
        assert fetch('switch')==len(DATA) and any(i%131072 for i,j in requests)
        fetch('cancel',expected=3)
        saved=sum(f.stat().st_size for f in (tmp/'cancel').glob('payload*'))
        assert 0<saved<len(DATA) and fetch('resume','cancel')==len(DATA)-saved
        for mode in ('ignore','drop','throttle','corrupt','stall'):
            fetch(mode)
        start=time.monotonic()
        assert fetch('tail')==len(DATA)
        offsets=[a for a,b in requests if a<131072]
        assert len(offsets)==3 and 0==offsets[0]<offsets[1]<offsets[2],offsets
        assert all(a<131072 for a,b in requests[-2:])
        print('Only the slow block retried twice:',offsets,'elapsed',round(time.monotonic()-start,1))
        fetch('wrong',expected=4)
        fetch('missing',expected=4)
        server.shutdown()
        print('PASS')

if __name__=='__main__':
    run()
