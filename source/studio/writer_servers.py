"""Background discovery of running APIs. No loading, starting or selecting models."""
import concurrent.futures, copy, ipaddress, json, os, socket, subprocess, threading, time
from .discovery import PORTS, discover_servers, probe
from .settings import local_address

def local_networks():
    if os.name!='nt':return []
    try:
        script="Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.AddressState -eq 'Preferred' -and $_.InterfaceAlias -notmatch 'Loopback|VPN|Tailscale|WireGuard' } | Select-Object IPAddress,PrefixLength | ConvertTo-Json -Compress"
        run=subprocess.run(['powershell.exe','-NoProfile','-Command',script],capture_output=True,timeout=5,creationflags=subprocess.CREATE_NO_WINDOW)
        rows=json.loads(run.stdout.decode('utf-8-sig') or '[]');rows=[rows] if isinstance(rows,dict) else rows
        result=[]
        for row in rows:
            host=row['IPAddress']
            if local_address(host) and not host.startswith('127.'):
                # Never sweep an entire enterprise /8. Search the directly adjacent /24.
                network=ipaddress.ip_network(f"{host}/{max(24,int(row['PrefixLength']))}",strict=False)
                if network not in result:result.append(network)
        return result[:4]
    except (OSError,ValueError,KeyError,subprocess.TimeoutExpired):return []

def reachable(pair):
    host,port=pair
    try:
        with socket.create_connection((host,port),timeout=.15):return f'http://{host}:{port}/v1'
    except OSError:return None

class Search:
    def __init__(self,service):
        self.service=service;self.lock=threading.Lock();self.running=False;self.at=0
        self.value={'servers':[],'searching':False,'message':'Поиск ещё не запускался.'}
    def get(self, force=False):
        with self.lock:
            if not self.running and not self.service.closing.is_set() and (force or time.monotonic()-self.at>30):
                self.running=True;self.value['searching']=True;self.value['message']='Ищем работающие серверы на компьютере…'
                threading.Thread(target=self.run,daemon=True,name='writer-server-search').start()
            return copy.deepcopy(self.value)
    def publish(self,servers,message):
        with self.lock:self.value.update(servers=servers,message=message)
    def run(self):
        try:
            found=discover_servers(self.service.settings.get().get('base_url'))
            self.publish(found,'Проверяем соседние устройства в локальной сети…')
            networks=local_networks();seen={s['base_url'] for s in found}
            pairs=((str(host),port) for net in networks for host in net.hosts() for port in PORTS)
            pool=concurrent.futures.ThreadPoolExecutor(max_workers=48)
            try:
                for base in pool.map(reachable,pairs):
                    if self.service.closing.is_set():break
                    if not base or base in seen:continue
                    seen.add(base);server=probe(base)
                    if server:found.append(server);self.publish(found,'Найдены серверы · поиск сети продолжается…')
            finally:pool.shutdown(wait=False,cancel_futures=True)
            self.publish(found,f"Найдено серверов: {len(found)}. Выберите модель ниже." if found else 'Работающих серверов пока нет. Запустите сервер в LM Studio, Ollama или llama.cpp — он появится здесь автоматически.')
        except Exception:
            with self.lock:self.value['message']='Поиск не завершён. Повторная проверка произойдёт автоматически.'
        finally:
            with self.lock:self.at=time.monotonic();self.running=False;self.value['searching']=False

_creation_lock=threading.Lock()
def catalog(service, force=False):
    with _creation_lock:
        if not hasattr(service,'writer_server_search'):service.writer_server_search=Search(service)
    return service.writer_server_search.get(force)
