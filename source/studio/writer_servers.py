"""Explicit local writer discovery. Reads never initiate a probe or select a model."""
import copy
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
import ipaddress
import json
import os
import re
import socket
import subprocess
import threading
import time
from urllib.parse import urlsplit
import uuid

from . import discovery
from .discovery import PORTS, discover_servers, probe
from .llm import request_json
from .settings import local_address, validate_url
from .storage import StudioError

LAN_WORKERS = 4
REQUEST_INTERVAL = 1 / 20
_NETWORK_LIMIT = 2
_VIRTUAL = re.compile(r'virtual|hyper[\s-]?v|vethernet|vpn|tailscale|wireguard|wintun|'
                      r'\btap\b|\btun\b|loopback|vmware|vbox|docker|zerotier|wsl|mihomo', re.I)


def physical_networks(rows):
    """One private IPv4 segment per physical Ethernet/Wi-Fi adapter, at most /24."""
    own, selected, interfaces = set(), [], set()
    for row in rows:
        try:
            address = ipaddress.IPv4Address(row['IPAddress'])
            own.add(address)
            if (row.get('Hardware') is not True or row.get('Virtual') is not False
                    or row.get('Type') not in (6, 71)
                    or _VIRTUAL.search(f"{row.get('Alias', '')} {row.get('Description', '')}")
                    or address.is_loopback or not local_address(str(address))):
                continue
            index = int(row['Index'])
            prefix = int(row['PrefixLength'])
            if index <= 0 or index in interfaces or not 1 <= prefix <= 30:
                continue
            network = ipaddress.IPv4Network((address, max(24, prefix)), strict=False)
            if len(selected) < _NETWORK_LIMIT and not any(other.overlaps(network) for other in selected):
                interfaces.add(index)
                selected.append(network)
        except (ValueError, KeyError, TypeError):
            continue
    return selected, own


def local_networks():
    if 'MINIMAX_QA_WORK' in os.environ or os.name != 'nt':
        return [], set()
    # Do not infer the physical LAN from a default route, which may belong to a VPN.
    script = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Get-NetAdapter -Physical | Where-Object { $_.Status -eq 'Up' } | Sort-Object ifIndex | ForEach-Object {
    $adapter = $_
    $type = $adapter.InterfaceType
    if (-not $type) { $type = $adapter.ifType }
    Get-NetIPAddress -InterfaceIndex $adapter.ifIndex -AddressFamily IPv4 -AddressState Preferred -ErrorAction SilentlyContinue |
        ForEach-Object {
            [PSCustomObject]@{
                IPAddress=$_.IPAddress; PrefixLength=$_.PrefixLength; Index=$adapter.ifIndex
                Type=[int]$type; Hardware=$adapter.HardwareInterface; Virtual=$adapter.Virtual
                Alias=$adapter.Name; Description=$adapter.InterfaceDescription
            }
        }
} | ConvertTo-Json -Compress
"""
    result = subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', script],
                            capture_output=True, timeout=5, check=True, creationflags=subprocess.CREATE_NO_WINDOW)
    data = json.loads(result.stdout.decode('utf-8-sig').strip() or '[]')
    return physical_networks([data] if isinstance(data, dict) else data)


def reachable(pair):
    if 'MINIMAX_QA_WORK' in os.environ:
        return None
    host, port = pair
    try:
        with socket.create_connection((host, port), timeout=.15):
            return f'http://{host}:{port}/v1'
    except OSError:
        return None


def _loopback(host):
    return host == 'localhost' or ipaddress.ip_address(host).is_loopback


def _own_port(parsed, studio_port):
    port = parsed.port if parsed.port is not None else (443 if parsed.scheme == 'https' else 80)
    return port == studio_port


def _local_extra(settings, studio_port):
    if settings.get('provider') == 'local':
        try:
            base = validate_url(settings.get('base_url', ''), local_only=True, allow_lan=True)
            parsed = urlsplit(base)
            if _loopback(parsed.hostname) and not _own_port(parsed, studio_port):
                return base
        except StudioError:
            pass
    return None


def _check_models(settings, selected, base):
    if 'MINIMAX_QA_WORK' in os.environ:
        raise StudioError('Проверка сети отключена на тестовом стенде.', 409)
    # key_for is bound to the exact saved provider and URL, never a discovery result.
    key = settings.key_for(selected)
    return request_json(base + '/models', headers={'Authorization': 'Bearer ' + key} if key else {}, timeout=2)


def _empty():
    return dict(id=None, scope=None, searching=False, message='Поиск ещё не запускался.',
                servers=[], checked=0, total=0, cancelled=False)


class Search:
    def __init__(self, service):
        self.service = service
        self.lock = threading.Lock()
        self.value = _empty()
        self.results = {'local': {}, 'lan': {}}
        self.busy = False
        self.closed = False
        self.cancel_event = threading.Event()
        self.rate_lock = threading.Lock()
        self.next_start = 0.0

    def get(self, force=False):
        with self.lock:
            return copy.deepcopy(self.value)

    def _available(self):
        if self.closed or self.service.closing.is_set() or getattr(self.service, 'disable_writer_discovery', False):
            raise StudioError('Поиск серверов отключён.', 409)
        if self.busy:
            raise StudioError('Предыдущая проверка завершается. Повторите запуск.', 409)

    def check(self):
        with self.lock:
            self._available()
            self.busy = True
        try:
            selected = self.service.settings.get()
            if selected.get('provider') != 'local':
                raise StudioError('Сначала сохраните адрес локального сервера.', 409)
            base = validate_url(selected.get('base_url', ''), local_only=True, allow_lan=True)
            parsed = urlsplit(base)
            if _loopback(parsed.hostname) and _own_port(parsed, getattr(self.service, 'studio_http_port', None)):
                raise StudioError('Указан адрес самой Studio. Выберите адрес сервера модели.', 409)
            if self.closed or self.service.closing.is_set():
                raise StudioError('Studio завершает работу.', 409)
            try:
                reply = _check_models(self.service.settings, selected, base)
                models = reply['data']
                if not isinstance(models, list):
                    raise ValueError()
            except Exception:
                # A server error may contain request headers or private response data.
                return dict(available=False, model_available=None,
                            message='Не удалось получить список моделей. Проверьте адрес, доступность сервера и ключ.')
            model = selected.get('model')
            present = any(isinstance(item, dict) and item.get('id') == model for item in models) if model else None
            return dict(available=True, model_available=present,
                        message='Выбранная модель доступна.' if present else
                        'Сервер доступен, выбранной модели нет в списке.' if model else 'Сервер доступен.')
        finally:
            with self.lock:
                self.busy = False

    def start(self, scope):
        if scope not in ('local', 'lan'):
            raise StudioError('Выберите область поиска local или lan.')
        with self.lock:
            if self.value['searching']:
                return copy.deepcopy(self.value)
            self._available()
            self.busy = True
            self.cancel_event = threading.Event()
            self.value.update(id=uuid.uuid4().hex, scope=scope, searching=True, cancelled=False, checked=0, total=0,
                              message='Проверяем этот компьютер…' if scope == 'local' else 'Определяем физические сети…')
            self.found = {}
            self.worker = threading.Thread(target=self._run, args=(scope,), daemon=True, name='writer-server-search')
            try:
                self.worker.start()
            except RuntimeError:
                self.busy = False
                self.value.update(searching=False, message='Не удалось запустить поиск.')
                raise StudioError(self.value['message'], 503)
            return copy.deepcopy(self.value)

    def cancel(self, search_id):
        with self.lock:
            if not search_id or search_id != self.value['id']:
                raise StudioError('Этот поиск уже сменился. Обновите список серверов.', 409)
            if self.value['searching']:
                self._stop()
            return copy.deepcopy(self.value)

    def close(self):
        with self.lock:
            self.closed = True
            if self.value['searching']:
                self._stop()

    def _stop(self):
        self.cancel_event.set()
        self.value.update(searching=False, cancelled=True, message='Поиск остановлен. Найденные серверы сохранены.')

    def _cancelled(self):
        return self.cancel_event.is_set() or self.service.closing.is_set()

    def _permit(self):
        # A single clock covers the TCP checks and every metadata request.
        with self.rate_lock:
            if self._cancelled() or self.cancel_event.wait(max(0, self.next_start - time.monotonic())):
                return False
            self.next_start = time.monotonic() + REQUEST_INTERVAL
            return not self._cancelled()

    def _fetch(self, url):
        return discovery.local_json(url) if self._permit() else None

    def _lan_server(self, pair):
        base = reachable(pair) if self._permit() else None
        if base and not self._cancelled():
            return probe(base, cancelled=self._cancelled, fetch=self._fetch)
        return None

    def _progress(self, checked, total, server):
        with self.lock:
            if self._cancelled():
                return
            self.value.update(checked=checked, total=total)
            if self.value['scope'] == 'lan':
                self.value['message'] = 'Проверяем серверы в локальной сети…'
            if server:
                self.found[server['base_url']] = copy.deepcopy(server)
                self._merge()

    def _merge(self):
        scope = self.value['scope']
        other = 'lan' if scope == 'local' else 'local'
        self.value['servers'] = list((self.results[other] | self.results[scope] | self.found).values())

    def _run(self, scope):
        failed = False
        try:
            if self._cancelled():
                return
            if scope == 'local':
                port = getattr(self.service, 'studio_http_port', None)
                extra = _local_extra(self.service.settings.get(), port)
                servers = discover_servers(extra, cancelled=self._cancelled, progress=self._progress,
                                           exclude_port=port, fetch=self._fetch)
                with self.lock:
                    if not self._cancelled():
                        self.found.update((s['base_url'], s) for s in servers)
            else:
                self._lan()
        except Exception:
            failed = True
        finally:
            with self.lock:
                if self._cancelled():
                    self._stop()
                elif failed:
                    self.value['message'] = 'Проверка прервана. Можно повторить поиск или указать адрес вручную.'
                elif scope == 'lan' and not self.value['total']:
                    self.value['message'] = 'Подходящих физических сетей нет. Укажите адрес сервера вручную.'
                else:
                    self.value['message'] = (f'Найдено серверов: {len(self.found)}.' if self.found else
                                             'Серверы не найдены. Проверьте сервер или укажите его адрес вручную.')
                    self.results[scope] = {}
                self.results[scope].update(self.found)
                self._merge()
                self.value['searching'] = self.busy = False

    def _lan(self):
        networks, own = local_networks()
        hosts = [str(address) for network in networks for address in network.hosts() if address not in own]
        total = len(hosts) * len(PORTS)
        self._progress(0, total, None)
        if not total or self._cancelled():
            return
        # Never queue an entire subnet, even with multiple active interfaces.
        pairs = ((host, port) for host in hosts for port in PORTS)
        checked, pending = 0, set()
        with ThreadPoolExecutor(max_workers=LAN_WORKERS, thread_name_prefix='writer-lan') as pool:
            while checked < total and not self._cancelled():
                while len(pending) < LAN_WORKERS and checked + len(pending) < total and not self._cancelled():
                    pending.add(pool.submit(self._lan_server, next(pairs)))
                done, pending = wait(pending, timeout=.1, return_when=FIRST_COMPLETED)
                for future in done:
                    checked += 1
                    self._progress(checked, total, future.result())
            for future in pending:
                future.cancel()


_creation_lock = threading.Lock()


def search(service):
    with _creation_lock:
        if not hasattr(service, 'writer_server_search'):
            service.writer_server_search = Search(service)
        return service.writer_server_search


def catalog(service, force=False):
    # Keep old callers harmless. Even refresh=1 only reads the last snapshot.
    current = getattr(service, 'writer_server_search', None)
    return current.get() if current else _empty()
