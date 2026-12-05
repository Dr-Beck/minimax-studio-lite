"""Explicit, resumable downloads of the shipped H3 profile. No arbitrary URLs."""
from __future__ import annotations
import hashlib
import errno
import socket
import ssl
import logging
import json
from concurrent.futures import ThreadPoolExecutor, as_completed
import os
from pathlib import Path
import shutil
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit, unquote
import re

from .discovery import find_model
from .storage import StudioError

STREAM_COUNTS = (1, 4, 8, 16)
CHUNK_SIZE = 64 * 1024 * 1024


class RangeUnsupported(StudioError):
    pass


def receipt_for(target):
    return Path(str(target) + '.studio-download.parts.json')


def read_receipt(target, size, sha):
    path = receipt_for(target)
    if not path.exists():
        return None
    try:
        value = json.loads(path.read_text(encoding='utf-8'))
        if value['size'] != size or value['sha256'] != sha or value['chunk_size'] != CHUNK_SIZE:
            raise ValueError()
        count = (size + CHUNK_SIZE - 1) // CHUNK_SIZE
        if not isinstance(value['done'], list) or any(type(i) is not int or not 0 <= i < count for i in value['done']):
            raise ValueError()
        value['done'] = sorted(set(value['done']))
        return value
    except (OSError, ValueError, KeyError, TypeError):
        raise StudioError('Повреждена запись продолжения скачивания: ' + path.name)


def save_receipt(target, value):
    path = receipt_for(target)
    temporary = Path(str(path) + '.tmp')
    with temporary.open('w', encoding='utf-8') as stream:
        json.dump(value, stream)
        stream.flush()
        os.fsync(stream.fileno())
    temporary.replace(path)


def _download_parallel(item, target, cancel, progress, threads=16, opener=None, url=None):
    """Disjoint byte ranges, durable completed chunks, then whole-file SHA256."""
    if type(threads) is not int or threads not in STREAM_COUNTS:
        raise StudioError('Выберите 1, 4, 8 или 16 потоков.')
    category, name, size, expected = item
    if category == 'prism':
        from .prism_runtime import validate_download
        validate_download(name, size, expected, url)
    source = download_source(category, name, url)
    target = Path(target)
    if target.exists():
        raise StudioError('Файл уже существует. Он не будет заменён: ' + name)
    target.parent.mkdir(parents=True, exist_ok=True)
    part = Path(str(target) + '.studio-download.part')
    receipt = read_receipt(target, size, expected)
    if threads == 1:
        # A range file is preallocated: only its contiguous completed prefix is resumable.
        if receipt:
            prefix = 0
            while prefix in receipt['done']:
                prefix += 1
            if part.exists():
                with part.open('r+b') as stream:
                    stream.truncate(min(prefix * CHUNK_SIZE, size))
            receipt_for(target).unlink()
        return download_one(item, target, cancel, progress, opener, url=url)
    if cancel.is_set():
        raise StudioError('Скачивание остановлено. Можно продолжить позже.')
    if receipt is None:
        retained = part.stat().st_size if part.exists() else 0
        if retained > size:
            raise StudioError('Частичный файл больше ожидаемого размера.')
        receipt = {'size': size, 'sha256': expected, 'chunk_size': CHUNK_SIZE,
                   'done': list(range(retained // CHUNK_SIZE))}
        save_receipt(target, receipt)
    elif not part.exists() or part.stat().st_size != size:
        receipt['done'] = []
        save_receipt(target, receipt)
    with part.open('r+b' if part.exists() else 'w+b') as stream:
        stream.truncate(size)
    lock = threading.Lock()
    failed = threading.Event()
    done = set(receipt['done'])
    active = {}
    count = (size + CHUNK_SIZE - 1) // CHUNK_SIZE
    length = lambda i: min(CHUNK_SIZE, size - i * CHUNK_SIZE)

    def report():
        progress(sum(length(i) for i in done) + sum(active.values()), size)

    def chunk(index):
        start = index * CHUNK_SIZE
        end = start + length(index) - 1
        client = opener or urllib.request.build_opener(urllib.request.ProxyHandler({}), TrustedRedirect)
        for attempt in range(3):
            if cancel.is_set() or failed.is_set():
                raise StudioError('Скачивание остановлено. Готовые части сохранены.')
            try:
                request = urllib.request.Request(source, headers={'Range': f'bytes={start}-{end}', 'Accept-Encoding': 'identity'})
                with client.open(request, timeout=20) as response:
                    if response.status != 206 or response.headers.get('Content-Range', '') != f'bytes {start}-{end}/{size}':
                        raise RangeUnsupported('Источник не поддерживает корректное скачивание частями. Выберите 1 поток и повторите.')
                    received = 0
                    with part.open('r+b') as out:
                        out.seek(start)
                        while received < length(index):
                            if cancel.is_set() or failed.is_set():
                                raise StudioError('Скачивание остановлено. Готовые части сохранены.')
                            data = response.read(min(1024 * 1024, length(index) - received))
                            if not data:
                                raise OSError('Incomplete range')
                            out.write(data)
                            received += len(data)
                            with lock:
                                active[index] = received
                                report()
                        if response.read(1):
                            raise StudioError('Источник вернул лишние данные в части файла.')
                        out.flush()
                        os.fsync(out.fileno())
                    with lock:
                        active.pop(index, None)
                        done.add(index)
                        receipt['done'] = sorted(done)
                        save_receipt(target, receipt)
                        report()
                return
            except Exception as exc:
                with lock:
                    active.pop(index, None)
                if isinstance(exc, StudioError) or attempt == 2 or cancel.is_set():
                    failed.set()
                    raise
                logging.getLogger(__name__).warning('Retry model range %s bytes=%s-%s attempt=%s/3: %s', name, start, end, attempt+2, type(exc).__name__)
    report()
    with ThreadPoolExecutor(max_workers=threads, thread_name_prefix='model-range') as pool:
        futures = [pool.submit(chunk, i) for i in range(count) if i not in done]
        failures = []
        for future in as_completed(futures):
            try:future.result()
            except Exception as exc:failures.append(exc)
        if failures:
            raise next((exc for exc in failures if isinstance(exc, RangeUnsupported)), next((exc for exc in failures if not isinstance(exc, StudioError)), failures[0]))
    progress(size, size)
    digest = hashlib.sha256()
    with part.open('rb') as stream:
        for data in iter(lambda: stream.read(8 * 1024 * 1024), b''):
            if cancel.is_set():
                raise StudioError('Проверка остановлена. Скачанные части сохранены.')
            digest.update(data)
    if digest.hexdigest() != expected:
        receipt['done'] = []
        save_receipt(target, receipt)
        raise StudioError('SHA256 не совпал. Модель не подключена. Повторите скачивание для получения частей заново.')
    if cancel.is_set():
        raise StudioError('Скачивание остановлено.')
    if os.name == 'nt':
        part.rename(target)
    else:
        os.link(part, target)
        part.unlink()
    receipt_for(target).unlink()

def _transient_network_error(exc):
    if isinstance(exc, urllib.error.HTTPError):
        return exc.code in (408, 429, 500, 502, 503, 504)
    if isinstance(exc, urllib.error.URLError):
        return _transient_network_error(exc.reason)
    if isinstance(exc, ssl.SSLError):
        return False
    if isinstance(exc, (TimeoutError, ConnectionError, socket.gaierror)):
        return True
    if isinstance(exc, OSError):
        return exc.errno in {errno.ECONNABORTED, errno.ECONNREFUSED, errno.ECONNRESET,
                             errno.ENETDOWN, errno.ENETUNREACH, errno.EHOSTUNREACH,
                             errno.ETIMEDOUT, errno.EPIPE} or str(exc) in ('Incomplete range', 'Incomplete model download')
    return False


def download_parallel(item, target, cancel, progress, threads=16, opener=None, url=None, status=None):
    """Resume transient network failures until cancellation; never retry disk/TLS/format errors."""
    attempts = 0
    while True:
        if cancel.is_set():
            raise StudioError('Скачивание остановлено. Можно продолжить позже.')
        if status: status('downloading')
        try:
            return _download_parallel(item, target, cancel, progress, threads, opener, url)
        except RangeUnsupported:
            if threads == 1: raise
            threads = 1
            if status: status('retrying')
        except OSError as exc:
            if not _transient_network_error(exc) or cancel.is_set(): raise
            attempts += 1
            if status: status('waiting_connection')
            logging.getLogger(__name__).warning('Waiting for network to resume model download: %s (%s)', item[1], type(exc).__name__)
            deadline = time.monotonic() + min(2 ** min(attempts - 1, 5), 30)
            while time.monotonic() < deadline:
                if cancel.is_set():
                    raise StudioError('Скачивание остановлено. Можно продолжить позже.')
                time.sleep(min(.2, max(0, deadline - time.monotonic())))


# Publisher pages checked 2026-09-10. Exact SHA256 binds each download even if main changes.
CATALOG = [
    ('diffusion_models', 'minimax_h3_ref2va_pruned_int8_convrot.safetensors', 20970379616, '9255f52b6677845ad238f20dfaafa94727053694127ab7f255c048f0f9365779'),
    ('diffusion_models', 'minimax_h3_fl2va_pruned_int8_convrot.safetensors', 20970379616, 'e889202c41dafb67b10d67b97f0d8541508036a6090af23425a5c2615d03c47a'),
    ('text_encoders', 'qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors', 15687142551, '35a88d51044231fe332301d7a62aa81e3f2cba62febeb446e2c1e3e0ef76f2c6'),
    ('vae', 'minimax_h3_video_vae_fp16.safetensors', 5207808496, '7c1f131492e7eddacaac9069a61b81bdd39de5cc96561e677c5eab1cdce5e522'),
    ('vae', 'minimax_h3_audio_vae_fp32.safetensors', 605254808, '8e505d95dd1561d47abd43d4238fd40d9bb1ae9e147ed0a4cba778d76ae4db48'),
    ('loras', 'minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors', 1956193000, '2339acdf19bfe123f46b971ea35d367a84adb85de43627e1eceafa5a5b2b111e'),
    ('loras', 'minimax_h3_turbo_v4_step600_pruned_comfyui.safetensors', 620285592, '4f95afb2ab503eac876ae5571f4d78b0e0fd0198b626a89f4b7727018ed198a9'),
]

# Optional small-VRAM set: INT4 diffusion, an INT8 text encoder and an INT8
# video VAE. Kept separate from the 61.5 GiB base pack so a 12-16 GiB card is
# not forced to download both INT8 and INT4 variants.
COMPACT_CATALOG = [
    ('diffusion_models', 'minimax_h3_ref2va_pruned_int4_convrot.safetensors', 11337536776, '71b667abcdc16f11920b1a5aaa9e14521f0ac432377f1ee968ea0c500652fdc3'),
    ('diffusion_models', 'minimax_h3_fl2va_pruned_int4_convrot.safetensors', 11337536776, '02e079be1bfd75b7cb5be855249b52c05486b0e3ffa5ed222a5a5b84d3627c04'),
    ('text_encoders', 'qwen3vl_32b_minimax_h3_int8_convrot.safetensors', 27141342152, 'bc2ced0fbea64757fa9acddccfc0b3f4819d1dcf1da6c124d690d368be283923'),
    ('vae', 'minimax_h3_video_vae_int8_convrot.safetensors', 2811065184, '52a2c8c73583c86e4f41cdcce3a6ad0ea562987bc0bf3d60a0cef5f5c8e60c0e'),
]


def full_catalog():
    return list(dict(((row[0], row[1]), row) for row in (*CATALOG, *COMPACT_CATALOG)).values())


def source_url(category, name):
    name = name.replace('\\', '/').split('/')[-1]
    if name in {row[1] for row in COMPACT_CATALOG[:2]}:
        return 'https://huggingface.co/Merserk/MiniMax-H3-INT4-ConvRot/resolve/3c167bc916cab6cf3b85b9e3769952757ebb2e5d/' + name
    pins = json.loads((Path(__file__).resolve().parent.parent / 'integrations/deno/pins.json').read_text(encoding='utf-8'))['models']
    for row in pins:
        if row['name'] == name:
            return row['url'].replace('/resolve/main/', '/resolve/' + row['revision'] + '/')
    if name == CATALOG[-1][1]:
        return 'https://huggingface.co/drbaph/MiniMax-H3-Turbo-Lora-ComfyUI/resolve/main/' + name
    return 'https://huggingface.co/Comfy-Org/MiniMax-H3/resolve/main/' + category + '/' + name


def download_source(category, name, url=None):
    if category == 'prism':
        from .prism_runtime import source_for
        source = source_for(name)
        if url != source:
            raise StudioError('Неизвестный источник движка Prism.')
        return source
    if url is None:return source_url(category,name)
    if url == source_url(category, name):return url
    p=urlsplit(url)
    parts=unquote(p.path).split('/')[1:]
    if (p.scheme!='https' or p.netloc!='huggingface.co' or p.query or p.fragment
            or len(parts)<5 or parts[2]!='resolve' or not re.fullmatch(r'[a-f0-9]{40}',parts[3])
            or any(part in ('','.','..') or '\\' in part or ':' in part or any(ord(c)<32 for c in part) for part in parts)
            or not parts[-1].lower().endswith(('.safetensors', '.gguf'))):
        raise StudioError('Скачивание требует публичный Hugging Face URL с закреплённой ревизией.')
    return url


class TrustedRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        p = urlsplit(newurl)
        if p.scheme != 'https' or not p.hostname or not any(p.hostname == d or p.hostname.endswith('.' + d) for d in ('huggingface.co', 'hf.co')):
            raise StudioError('Источник перенаправил скачивание на неизвестный сервер.')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download_one(item, target, cancel, progress, opener=None, url=None):
    category, name, size, expected = item
    if category == 'prism':
        from .prism_runtime import validate_download
        validate_download(name, size, expected, url)
    source = download_source(category,name,url)
    if cancel.is_set():
        raise StudioError('Скачивание остановлено. Можно продолжить позже.')
    target = Path(target)
    if target.exists():
        raise StudioError('Файл уже существует. Он не будет заменён: ' + name)
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_suffix(target.suffix + '.studio-download.part')
    offset = part.stat().st_size if part.exists() else 0
    if offset > size:
        raise StudioError('Частичный файл больше ожидаемого. Уберите ' + part.name + ' и повторите.')
    digest = hashlib.sha256()
    if offset:
        with part.open('rb') as existing:
            for chunk in iter(lambda: existing.read(8 * 1024 * 1024), b''):
                if cancel.is_set():
                    raise StudioError('Скачивание остановлено. Можно продолжить позже.')
                digest.update(chunk)
    progress(offset, size)
    if offset < size:
        request = urllib.request.Request(source, headers={'Range': f'bytes={offset}-'} if offset else {})
        client = opener or urllib.request.build_opener(urllib.request.ProxyHandler({}), TrustedRedirect)
        with client.open(request, timeout=20) as response:
            if offset and response.status != 206:
                # A server may ignore Range; start a fresh complete stream, never append it.
                offset, digest = 0, hashlib.sha256()
            if offset and not response.headers.get('Content-Range', '').startswith(f'bytes {offset}-'):
                raise StudioError('Сервер вернул неверную позицию продолжения скачивания.')
            with part.open('ab' if offset else 'wb') as out:
                while True:
                    if cancel.is_set():
                        raise StudioError('Скачивание остановлено. Частичный файл сохранён для продолжения.')
                    chunk = response.read(4 * 1024 * 1024)
                    if not chunk:
                        break
                    offset += len(chunk)
                    if offset > size:
                        raise StudioError('Источник вернул файл неожиданного размера.')
                    out.write(chunk)
                    digest.update(chunk)
                    progress(offset, size)
    if offset != size:
        raise OSError('Incomplete model download')
    if digest.hexdigest() != expected:
        raise StudioError('Размер или SHA256 не совпал. Модель не подключена; уберите частичный файл и повторите скачивание.')
    if cancel.is_set():
        raise StudioError('Скачивание остановлено.')
    # Atomic publication, without overwriting a file created by another application.
    if os.name == 'nt':
        part.rename(target)
    else:
        os.link(part, target)
        part.unlink()


class ModelDownloads:
    def __init__(self, service):
        self.service = service
        self.lock = threading.Lock()
        self.cancel = threading.Event()
        self.state = {'status': 'idle'}

    def plan(self, path='', pack='base'):
        settings = self.service.settings.get()
        root = (self.service.store.root / (path or settings['comfy_path'])).resolve()
        if not (root / 'main.py').is_file() or not (root / 'comfy').is_dir():
            raise StudioError('Сначала выберите папку ComfyUI.')
        if pack not in ('base','recommended','compact','full','vae_fp16'):raise StudioError('Неизвестный комплект моделей.')
        catalog=(*COMPACT_CATALOG, *(row for row in CATALOG if row[0]=='loras' or (row[0]=='vae' and 'audio_vae' in row[1]))) if pack=='compact' else CATALOG
        if pack=='full':
            catalog = full_catalog()
        if pack=='vae_fp16':
            catalog = [row for row in CATALOG if row[0]=='vae' and row[1]=='minimax_h3_video_vae_fp16.safetensors']
        # The wizard explicitly offers both INT8 models, even if only INT4 was found.
        # Keep the manual repair plan based on the user's current selection.
        if pack in ('base', 'recommended'):
            from .h3_models import default_vae
            selected = settings.get('h3_video_vae') or default_vae(root, self.service.store.root)
            selected_base = selected.replace('\\', '/').split('/')[-1]
            selected_row = next((row for row in (*CATALOG, *COMPACT_CATALOG)
                                 if row[0] == 'vae' and row[1] == selected_base), None)
            if selected_row is None:
                raise StudioError('Выберите поддерживаемый видео-VAE MiniMax H3.')
            catalog = [((row[0], selected, *selected_row[2:]) if row[0] == 'vae' and 'video_vae' in row[1] else row)
                       for row in catalog]
        if pack=='compact' and settings.get('h3_video_vae'):
            selected = settings['h3_video_vae']
            selected_base = selected.replace('\\', '/').split('/')[-1]
            selected_row = next((row for row in (*CATALOG, *COMPACT_CATALOG)
                                 if row[0] == 'vae' and row[1] == selected_base), None)
            if selected_row is None:
                raise StudioError('Выберите поддерживаемый видео-VAE MiniMax H3.')
            if selected_base != 'minimax_h3_video_vae_int8_convrot.safetensors':
                catalog = [*catalog, (selected_row[0], selected, *selected_row[2:])]
        pinned={}
        files = []
        for item in catalog:
            category, name, size, sha = item
            if pack=='base' and category=='diffusion_models':
                from .h3_models import effective_model
                mode='fl2va' if 'fl2va' in name else 'ref2va'
                if find_model(root,category,effective_model(root,settings,mode,studio_root=self.service.store.root),studio_root=self.service.store.root):continue
            if pack=='base' and category == 'text_encoders' and settings.get('text_encoder') and find_model(root, category, settings['text_encoder'], studio_root=self.service.store.root):
                continue
            if not find_model(root, category, name, studio_root=self.service.store.root):
                if size is None or sha is None:
                    raise StudioError('Выбранный энкодер не найден: engine/models/text_encoders/' + name +
                                      '. Установите его или выберите доступный энкодер H3.')
                relative = Path(name.replace('\\', '/'))
                if relative.is_absolute() or any(p in ('..', '.') or ':' in p for p in relative.parts):
                    raise StudioError('Недопустимый путь модели.')
                target = root / 'models' / category / relative
                part = Path(str(target) + '.studio-download.part')
                retained = min(size, part.stat().st_size) if part.is_file() else 0
                receipt = read_receipt(target, size, sha)
                if receipt:
                    retained = sum(min(CHUNK_SIZE, size-i*CHUNK_SIZE) for i in receipt['done']) if part.is_file() and part.stat().st_size == size else 0
                files.append({'name': name, 'folder': category, 'bytes': size, 'remaining_bytes': size-retained, 'sha256': sha, 'url': pinned.get(name) or source_url(category, name)})
        return {'path': str(root), 'pack':pack,'files': files, 'bytes': sum(x['bytes'] for x in files),
                'remaining_bytes': sum(x['remaining_bytes'] for x in files),
                'free_bytes': shutil.disk_usage(root).free,
                'license_url': 'https://huggingface.co/Comfy-Org/MiniMax-H3',
                'message': 'Скачаются только отсутствующие файлы. Существующие модели не заменяются.'}

    def status(self):
        with self.lock:
            return dict(self.state)

    def start(self, path, threads=16, pack='base', configure=True):
        from .h3_terms import require
        require(self.service.store.root)
        if type(threads) is not int or threads not in STREAM_COUNTS:
            raise StudioError('Выберите 1, 4, 8 или 16 потоков.')
        plan = self.plan(path) if pack=='base' else self.plan(path,pack)
        if plan['free_bytes'] < plan['remaining_bytes'] + 512 * 1024 * 1024:
            raise StudioError('Недостаточно места для выбранного комплекта моделей.')
        with self.lock:
            if self.state['status'] in ('downloading', 'cancelling'):
                raise StudioError('Скачивание уже идёт.', 409)
            self.cancel.clear()
            self.state = {'status': 'downloading', 'message': 'Начинаем скачивание', 'bytes': 0, 'total_bytes': plan['bytes'], 'threads': threads}
        threading.Thread(target=self._run, args=(plan, threads, configure), daemon=True, name='studio-model-download').start()
        return self.status()

    def stop(self):
        self.cancel.set()
        with self.lock:
            if self.state['status'] == 'downloading':
                self.state['status'] = 'cancelling'
        return self.status()

    def _run(self, plan, threads=16, configure=True):
        completed = 0
        try:
            for file in plan['files']:
                if self.cancel.is_set():
                    raise StudioError('Скачивание остановлено.')
                item = (file['folder'],file['name'],file['bytes'],file['sha256'])
                from . import required_vae
                target = Path(plan['path']) / 'models' / file['folder'] / Path(file['name'].replace('\\', '/'))
                shared_key = str(target.resolve()).casefold()
                started = time.monotonic()
                initial = [None]
                def progress(done, total):
                    if initial[0] is None: initial[0] = done
                    elapsed = time.monotonic() - started
                    speed = max(0, done - initial[0]) / elapsed if elapsed > .1 and done < total and not self.cancel.is_set() else 0
                    with required_vae._locks_guard:
                        required_vae._active[shared_key] = {'name': file['name'], 'bytes_downloaded': done, 'bytes_total': total, 'bytes_per_second': speed, 'stage': 'verifying' if done == total else 'downloading'}
                    with self.lock:
                        self.state.update(message=('Проверяем SHA256: ' if done == total else 'Скачиваем: ') + file['name'], bytes=completed + done, filename=file['name'], file_bytes=done, file_total_bytes=total, bytes_per_second=speed, stage='verifying' if done == total else 'downloading')
                def stage(value):
                    with required_vae._locks_guard:
                        if shared_key in required_vae._active: required_vae._active[shared_key].update(stage=value, bytes_per_second=0)
                    with self.lock:
                        self.state.update(stage=value, bytes_per_second=0, filename=file['name'], message=('Ждём соединения: ' if value == 'waiting_connection' else 'Скачиваем: ') + file['name'])
                from .required_vae import target_lock
                lock = target_lock(target)
                while not lock.acquire(timeout=.2):
                    if self.cancel.is_set(): raise StudioError('Скачивание остановлено.')
                try:
                    if not find_model(Path(plan['path']), file['folder'], file['name'], studio_root=self.service.store.root):
                        download_parallel(item, target, self.cancel, progress, threads, url=file['url'], status=stage)
                finally:
                    with required_vae._locks_guard: required_vae._active.pop(shared_key, None)
                    lock.release()
                completed += file['bytes']
            self.service.discovery.cached = None
            from .discovery import inspect_installation
            settings = self.service.settings.get()
            item = inspect_installation(self.service.store.root, plan['path'], settings.get('python_path', ''), settings.get('text_encoder', ''))
            configured = False
            with self.service.store.lock:
                if configure and item['ready'] and not any(j['status'] in ('queued', 'running', 'cancelling') for j in self.service.jobs.values()):
                    self.service.settings.update({'comfy_path': item['comfy_path'], 'python_path': item['python_path'], 'text_encoder': item['encoder']})
                    configured = True
            with self.lock:
                self.state.update(status='ready', message='Модели скачаны и проверены. '+('Комплект подключён автоматически.' if configured else 'Завершите текущее задание или добавьте недостающие компоненты окружения, затем повторите поиск.'), bytes=completed)
        except Exception as exc:
            with self.lock:
                self.state.update(status='cancelled' if self.cancel.is_set() else 'error', message=str(exc) if isinstance(exc, StudioError) else 'Не удалось скачать модель. Проверьте интернет, доступ к Hugging Face и свободное место. Частичный файл сохранён.')
