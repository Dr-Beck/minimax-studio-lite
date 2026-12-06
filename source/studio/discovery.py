"""Bounded, credential-free discovery. Never starts WSL, a model or inference."""
from __future__ import annotations

import concurrent.futures
import ctypes
import json
import os
import re
import subprocess
import threading
import time
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit
from ctypes import wintypes

from .llm import NoRedirect
from .settings import validate_url
from .storage import StudioError
from .render_spec import FILMMAKER_PROFILE, KEYFRAME_PROFILE

PORTS = (1234, 11434, 30000, 30020, 8080, 8000, 5000, 5001, 1337)


def local_json(url, timeout=0.8):
    validate_url(url, local_only=True, allow_lan=True)
    # Local probes must bypass proxy environment and cannot follow redirects.
    with urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect).open(url, timeout=timeout) as response:
        data = response.read(1024 * 1024 + 1)
        if len(data) > 1024 * 1024:
            raise ValueError('oversized discovery response')
        return json.loads(data)


def listening_ports():
    ports = set(PORTS)
    if os.name == 'nt':
        try:
            result = subprocess.run(['netstat', '-an', '-p', 'tcp'], capture_output=True, timeout=3,
                                    creationflags=subprocess.CREATE_NO_WINDOW)
            for line in result.stdout.decode('ascii', errors='ignore').splitlines():
                fields = line.split()
                if len(fields) >= 4 and fields[0] == 'TCP' and fields[3] == 'LISTENING':
                    host, _, port = fields[1].rpartition(':')
                    if host in ('0.0.0.0', '127.0.0.1', '[::]', '[::1]') and port.isdigit() and 1024 <= int(port) <= 65535:
                        ports.add(int(port))
        except (OSError, subprocess.TimeoutExpired):
            pass
    return list(PORTS) + sorted(ports - set(PORTS))


def probe(base):
    try:
        value = local_json(base.rstrip('/') + '/models')
        if not isinstance(value, dict) or not isinstance(value.get('data'), list):
            return None
        advertised = {}
        for item in value.get('models', []):
            if isinstance(item, dict):
                advertised[item.get('name') or item.get('model')] = item.get('capabilities', [])
        server_vision = None
        root = base.rstrip('/').removesuffix('/v1')
        native_vision = {}
        lm_studio = False
        # OpenAI /v1/models omits LM Studio vision metadata. Its native API
        # reports capabilities per model and per loaded instance (custom IDs).
        for endpoint in ('/api/v1/models', '/api/v0/models'):
            try:
                native = local_json(root + endpoint)
                entries = native.get('models' if endpoint == '/api/v1/models' else 'data')
                if not isinstance(entries, list):
                    continue
                for item in entries:
                    if not isinstance(item, dict):
                        continue
                    if endpoint == '/api/v1/models':
                        if not item.get('key') or not isinstance(item.get('loaded_instances'), list):
                            continue
                        supported = (item.get('capabilities') or {}).get('vision')
                        ids = [item['key']] + [instance.get('id') for instance in item['loaded_instances'] if isinstance(instance, dict)]
                    else:
                        if item.get('type') not in ('vlm', 'llm', 'embeddings') or 'state' not in item:
                            continue
                        supported = item['type'] == 'vlm'
                        ids = [item.get('id')]
                    lm_studio = True
                    if isinstance(supported, bool):
                        native_vision.update({name: supported for name in ids if isinstance(name, str)})
                if lm_studio:
                    break
            except Exception:
                pass
        # /props is llama.cpp-specific; LM Studio returns a misleading HTTP 200
        # for this unsupported route. Never query it on a recognized LM Studio.
        if not lm_studio:
            try:
                props = local_json(root + '/props')
                if isinstance(props.get('modalities', {}).get('vision'), bool):
                    server_vision = props['modalities']['vision']
            except Exception:
                pass
        models = []
        for entry in value['data'][:100]:
            name = entry.get('id') if isinstance(entry, dict) else None
            if not isinstance(name, str) or not name.strip() or len(name) > 200:
                continue
            if any(word in name.lower() for word in ('embedding', 'embed-', 'rerank')):
                continue
            modalities = entry.get('inputModalities', entry.get('input_modalities'))
            caps = advertised.get(name, entry.get('capabilities', []))
            if name in native_vision:
                vision = native_vision[name]
            elif isinstance(modalities, list):
                vision = 'image' in modalities
            elif isinstance(caps, dict):
                vision = caps.get('vision') if isinstance(caps.get('vision'), bool) else server_vision
            else:
                vision = True if isinstance(caps, list) and ('vision' in caps or 'multimodal' in caps) else server_vision
            models.append({'id': name, 'name': name, 'vision': vision,
                           'vision_status': 'advertised' if vision is True else 'unsupported' if vision is False else 'unknown',
                           'vision_message': 'Сервер заявляет поддержку картинок' if vision is True else 'Сервер работает только с текстом' if vision is False else 'Поддержка картинок не подтверждена сервером'})
        port = urlsplit(base).port
        return {'base_url': base, 'name': 'LM Studio' if lm_studio else {1234: 'LM Studio', 11434: 'Ollama'}.get(port, 'Локальный сервер'),
                'models': models, 'status': 'available' if models else 'empty',
                'message': 'Список моделей доступен. Генерация не запускалась.' if models else 'Сервер найден, но текстовые модели не опубликованы.'}
    except (Exception,):
        return None


def discover_servers(extra=None):
    bases = [f'http://127.0.0.1:{p}/v1' for p in listening_ports()]
    if os.name=='nt':
        try:
            result=subprocess.run(['netstat','-an','-p','tcp'],capture_output=True,timeout=3,creationflags=subprocess.CREATE_NO_WINDOW)
            from .settings import local_address
            for line in result.stdout.decode('ascii',errors='ignore').splitlines():
                fields=line.split()
                if len(fields)<4 or fields[0]!='TCP' or fields[3]!='LISTENING':continue
                host,_,port=fields[1].rpartition(':');host=host.strip('[]')
                if port.isdigit() and local_address(host) and host not in ('127.0.0.1','localhost'):
                    bases.append(f'http://[{host}]:{port}/v1' if ':' in host else f'http://{host}:{port}/v1')
        except (OSError,subprocess.TimeoutExpired):pass
    if extra:
        try:
            validate_url(extra, local_only=True, allow_lan=True)
            bases.insert(0, extra.rstrip('/'))
        except StudioError:
            pass
    bases = list(dict.fromkeys(bases))
    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
        found = [x for x in pool.map(probe, bases) if x]
    return found


def lm_studio_running():
    """Only the already open desktop app may trigger API startup."""
    if os.name != 'nt':
        return False
    psapi, kernel = ctypes.WinDLL('psapi'), ctypes.WinDLL('kernel32')
    psapi.EnumProcesses.argtypes = [ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p]
    kernel.OpenProcess.restype = ctypes.c_void_p
    kernel.QueryFullProcessImageNameW.argtypes = [ctypes.c_void_p, wintypes.DWORD, ctypes.c_wchar_p, ctypes.c_void_p]
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    pids = (wintypes.DWORD * 8192)()
    used = wintypes.DWORD()
    if not psapi.EnumProcesses(pids, ctypes.sizeof(pids), ctypes.byref(used)):
        return False
    for pid in pids[:used.value // ctypes.sizeof(wintypes.DWORD)]:
        handle = kernel.OpenProcess(0x1000, False, pid)
        if not handle:
            continue
        try:
            path = ctypes.create_unicode_buffer(32768)
            length = wintypes.DWORD(len(path))
            if kernel.QueryFullProcessImageNameW(handle, 0, path, ctypes.byref(length)) and Path(path.value).name.casefold() == 'lm studio.exe':
                return True
        finally:
            kernel.CloseHandle(handle)
    return False


def start_running_lm_studio():
    """Start only its loopback API. Never load a model or start the desktop app."""
    cli = Path.home() / '.lmstudio/bin/lms.exe'
    if not cli.is_file() or not lm_studio_running():
        return None
    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    try:
        status = subprocess.run([str(cli), 'server', 'status', '--json'], capture_output=True,
                                timeout=5, creationflags=flags)
        value = json.loads(status.stdout) if status.returncode == 0 else {}
        if not value.get('running'):
            started = subprocess.run([str(cli), 'server', 'start', '--bind', '127.0.0.1'],
                                     capture_output=True, timeout=10, creationflags=flags)
            if started.returncode != 0:
                return None
            status = subprocess.run([str(cli), 'server', 'status', '--json'], capture_output=True,
                                    timeout=5, creationflags=flags)
            value = json.loads(status.stdout) if status.returncode == 0 else {}
        port = value.get('port')
        return f'http://127.0.0.1:{port}/v1' if value.get('running') and type(port) is int and 0 < port < 65536 else None
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def relative(root, path):
    try:
        return os.path.relpath(path, root)
    except ValueError:
        return str(path)


def find_model(comfy, category, filename, studio_root=None):
    from .model_paths import resolve_model
    found = resolve_model(comfy, category, filename, studio_root=studio_root)
    return found[0] if found else None


def installation_paths(root, configured='', supplied=''):
    root = Path(root)
    seeds = [root / configured] if configured else []
    if supplied:
        path = Path(supplied.strip().strip('"'))
        if str(path).startswith(('\\\\', '//')):
            raise StudioError('Выберите папку на этом компьютере, не сетевую папку.')
        seeds.insert(0, root / path)
    seeds += [root / 'engine', root / 'MiniMaxRuntime' / 'ComfyUI', root.parent / 'ComfyUI', root.parent, root.parent.parent,
              Path.home()/'Desktop',Path.home()/'Downloads',Path.home()/'Documents']
    if os.name=='nt':
        for drive in 'CDEFG':
            for name in ('ComfyUI_windows_portable','ComfyUI','AI'):
                candidate=Path(drive+':/')/name
                if candidate.is_dir():seeds.append(candidate)
    candidates = []
    for seed in seeds:
        for path in (seed, seed / 'ComfyUI'):
            if (path / 'main.py').is_file() and (path / 'comfy').is_dir():
                candidates.append(path.resolve())
        # One directory level only, never search the whole drive.
        try:
            for child in list(seed.iterdir())[:200]:
                if child.is_dir() and ('comfy' in child.name.lower() or 'minimax' in child.name.lower()):
                    for path in (child, child / 'ComfyUI', child / 'MiniMaxRuntime' / 'ComfyUI'):
                        if (path / 'main.py').is_file() and (path / 'comfy').is_dir():
                            candidates.append(path.resolve())
        except OSError:
            pass
    return list(dict.fromkeys(candidates))[:12]


def encoders(comfy, studio_root=None):
    from .model_paths import model_bases, iter_model_files, safe_model_file
    result = []
    seen = set()
    canonical = Path(FILMMAKER_PROFILE['encoder'].replace('\\', '/')).name
    local_folder = (Path(studio_root) / 'engine/models/text_encoders').resolve() if studio_root else None
    for base in model_bases(comfy, 'text_encoders', studio_root=studio_root):
        if not base.is_dir():
            continue
        for path in iter_model_files(base):
                name = path.name
                local = local_folder is not None and path.is_relative_to(local_folder)
                if name.lower().endswith('.safetensors') and (local or ('minimax' in name.lower() and 'h3' in name.lower())) and safe_model_file(path, base):
                    key = str(path.relative_to(base))
                    if key.casefold() in seen or not path.resolve().is_relative_to(base.resolve()):
                        continue
                    seen.add(key.casefold())
                    result.append({'id': key, 'name': name, 'bytes': path.stat().st_size,
                                   'verified': name == canonical, 'folder': str(base),
                                   'note': 'Профиль Studio' if name == canonical else 'Добавлен пользователем' if local else 'Другой вариант H3'})
    return sorted(result, key=lambda x: (not x['verified'], x['name']))


def inspect_installation(root, comfy, python_path='', encoder=''):
    comfy, root = Path(comfy), Path(root)
    choices = [root / python_path] if python_path else []
    choices += [comfy.parent / 'python_embeded/python.exe', comfy / '.venv/Scripts/python.exe', comfy / 'venv/Scripts/python.exe']
    python = next((p.resolve() for p in choices if p.is_file()), None)
    options = encoders(comfy, studio_root=root)
    selected = next((x['id'] for x in options if x['id'].replace('\\', '/') == encoder.replace('\\', '/')), None)
    selected = selected or next((x['id'] for x in options if x['verified']), None) or (options[0]['id'] if len(options) == 1 else '')
    checks = [{'name': 'ComfyUI с поддержкой MiniMax H3', 'ok': (comfy / 'comfy_extras/nodes_minimax_h3.py').is_file(),
               'help': 'Нужна сборка ComfyUI с MiniMax H3, обычной старой установки недостаточно.'},
              {'name': 'Python и окружение MiniMax', 'ok': bool(python), 'help': 'Выберите python.exe именно из установленной сборки MiniMax.'},
              {'name': 'Узлы Studio и H3SLA', 'ok': all((root / 'engine/custom_nodes' / n / '__init__.py').is_file() for n in ('studio_bridge', 'H3SLA')),
               'help': 'Скопируйте программу целиком: папка engine/custom_nodes должна быть рядом.'},
              {'name': 'Текстовый энкодер MiniMax H3', 'ok': bool(selected), 'help': 'Выберите H3-энкодер в формате safetensors. GGUF требует другого загрузчика.'}]
    profiles = {}
    from .h3_models import automatic_model, VIDEO_VAES
    for label, profile in [('standard', FILMMAKER_PROFILE), ('keyframes', KEYFRAME_PROFILE)]:
        files = []
        for key, directories in [('model', ('diffusion_models', 'unet')), ('video_vae', ('vae',)), ('audio_vae', ('vae',)), ('lora', ('loras',))]:
            name = profile[key]
            if key=='model':name=automatic_model(comfy,'ref2va' if label=='standard' else 'fl2va',studio_root=root)['model']
            if key=='video_vae':name=next((v for v in VIDEO_VAES if find_model(comfy,'vae',v,studio_root=root)),name)
            found = find_model(comfy, directories[0], name, studio_root=root)
            files.append({'name': name, 'key': key, 'ok': bool(found), 'resolved': found,
                          'folder': directories[0]})
        profiles[label] = {'files': files, 'ready': all(c['ok'] for c in checks) and all(f['ok'] for f in files)}
    return {'path': str(comfy), 'comfy_path': relative(root, comfy), 'python_path': relative(root, python) if python else '',
            'encoders': options, 'encoder': selected, 'checks': checks, 'profiles': profiles,
            'ready': profiles['standard']['ready'],
            'note': 'Проверены файлы. Драйвер, GPU и загрузка узлов проверяются при запуске движка.'}


class Discovery:
    def __init__(self, service):
        self.service = service
        self.lock = threading.Lock()
        self.cached = None
        self.cached_at = 0

    def servers(self):
        with self.lock:
            if self.cached and time.monotonic() - self.cached_at < 3:
                return self.cached['servers']
            servers = discover_servers(self.service.settings.get().get('base_url'))
            if self.cached:
                self.cached = dict(self.cached, servers=servers)
                self.cached_at = time.monotonic()
            return servers

    def scan(self, supplied=''):
        with self.lock:
            settings = self.service.settings.get()
            root = self.service.store.root
            configured = (root / settings['comfy_path']).resolve()
            # Refresh files on explicit discovery. A server refresh must never
            # extend the lifetime of an old selection or a partial inventory.
            installs = []
            for path in installation_paths(root, settings.get('comfy_path', ''), supplied):
                selected = path.resolve() == configured
                item = inspect_installation(root, path, settings.get('python_path', '') if selected else '',
                                            settings.get('text_encoder', ''))
                installs.append(dict(item, selected=selected))
            result = {'installations': installs, 'servers': discover_servers(settings.get('base_url')), 'scanned_at': time.time()}
            if not supplied:
                self.cached, self.cached_at = result, time.monotonic()
            return result

    def auto(self):
        result = self.scan()
        if any(j['status'] in ('queued', 'running', 'cancelling') for j in self.service.jobs.values()):
            return dict(result, applied=[], message='Идёт задание. Подключения не менялись.')
        applied, patch = [], {}
        settings = self.service.settings.get()
        configured = (self.service.store.root / settings['comfy_path']).resolve()
        installs = [x for x in result['installations'] if x['ready']]
        # Never redirect a live, already configured renderer to another installation.
        chosen = next((x for x in installs if Path(x['path']) == configured), None)
        if chosen is None and not (configured / 'main.py').is_file() and len(installs) == 1 and self.service.engine.status()['status'] != 'ready':
            chosen = installs[0]
        if chosen and (not (configured / 'main.py').is_file() or not settings.get('text_encoder')):
            patch.update(comfy_path=chosen['comfy_path'], python_path=chosen['python_path'], text_encoder=chosen['encoder'])
            applied.append('MiniMax и энкодер найдены')
        # Discovery never chooses a writer, even if only one model was found.
        if patch:
            with self.service.store.lock:
                if self.service.settings.get() == settings and not any(j['status'] in ('queued', 'running', 'cancelling') for j in self.service.jobs.values()):
                    self.service.settings.update(patch)
                else:
                    applied = []
        if applied:
            result = self.scan()
        return dict(result, applied=applied)
