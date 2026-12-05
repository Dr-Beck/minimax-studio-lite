"""Explicit first-run restoration of the pinned Lite runtime files."""
import hashlib
import http.client
import io
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import ssl
import stat
import tempfile
import threading
import urllib.request
import urllib.error
from urllib.parse import urlsplit
import zipfile

from .storage import StudioError

MANIFEST = 'integrations/release/lite-runtime-packages.json'
MANIFEST_SHA256 = 'a38d5661e67f81493d0c43910d9a0ee1b8ab504b3f16ebe0d490d25c74f4ee93'
MAXINE = {'name': 'NVIDIA Maxine Video Effects', 'version': '0.1.0.1', 'size': 490396952, 'sha256': 'b6cfaff5f435ad18329a1e1c1ac3ceb36f2aa6cfb0774d271c0bcc3aeaf31c53', 'url': 'https://pypi.nvidia.com/nvidia-vfx/nvidia_vfx-0.1.0.1-cp312-abi3-win_amd64.whl', 'filename': 'nvidia_vfx-0.1.0.1-cp312-abi3-win_amd64.whl', 'files': ['MiniMaxRuntime/python_embeded/Lib/site-packages/nvvfx/__init__.py', 'MiniMaxRuntime/python_embeded/Lib/site-packages/nvvfx/_ext.pyd', 'MiniMaxRuntime/python_embeded/Lib/site-packages/nvvfx/_lib_loader.py', 'MiniMaxRuntime/python_embeded/Lib/site-packages/nvvfx/effects/__init__.py', 'MiniMaxRuntime/python_embeded/Lib/site-packages/nvvfx/effects/base.py', 'MiniMaxRuntime/python_embeded/Lib/site-packages/nvvfx/effects/video_super_res.py', 'MiniMaxRuntime/python_embeded/Lib/site-packages/nvvfx/libs/nppc64_12.dll', 'MiniMaxRuntime/python_embeded/Lib/site-packages/nvvfx/libs/nppial64_12.dll', 'MiniMaxRuntime/python_embeded/Lib/site-packages/nvvfx/libs/nppicc64_12.dll', 'MiniMaxRuntime/python_embeded/Lib/site-packages/nvvfx/libs/nppidei64_12.dll', 'MiniMaxRuntime/python_embeded/Lib/site-packages/nvvfx/libs/nppif64_12.dll', 'MiniMaxRuntime/python_embeded/Lib/site-packages/nvvfx/libs/nppig64_12.dll', 'MiniMaxRuntime/python_embeded/Lib/site-packages/nvvfx/libs/nppim64_12.dll', 'MiniMaxRuntime/python_embeded/Lib/site-packages/nvvfx/libs/nppist64_12.dll', 'MiniMaxRuntime/python_embeded/Lib/site-packages/nvvfx/libs/nppitc64_12.dll', 'MiniMaxRuntime/python_embeded/Lib/site-packages/nvvfx/libs/NVCVImage.dll', 'MiniMaxRuntime/python_embeded/Lib/site-packages/nvvfx/libs/nvinfer_10.dll', 'MiniMaxRuntime/python_embeded/Lib/site-packages/nvvfx/libs/nvinfer_plugin_10.dll', 'MiniMaxRuntime/python_embeded/Lib/site-packages/nvvfx/libs/nvngx_vsr.dll', 'MiniMaxRuntime/python_embeded/Lib/site-packages/nvvfx/libs/nvngxruntime.dll', 'MiniMaxRuntime/python_embeded/Lib/site-packages/nvvfx/libs/nvonnxparser_10.dll', 'MiniMaxRuntime/python_embeded/Lib/site-packages/nvvfx/libs/nvVFXVideoSuperRes.dll', 'MiniMaxRuntime/python_embeded/Lib/site-packages/nvvfx/libs/NVVideoEffects.dll']}

DESTINATIONS = ('MiniMaxRuntime/python_embeded/Lib/site-packages/',
                'runtime/python/Lib/site-packages/', 'runtime/face_refine/python/')
NODE_DESTINATION = 'engine/custom_nodes/H3-Optimizations/'
NODE_ARCHIVE_PREFIX = 'H3-Optimizations-862774944a331bc1a66cee1cf805b94bd138ebbe/'
UPSCALER_DESTINATION = 'engine/custom_nodes/H3-Latent-Upscaler/'
UPSCALER_ARCHIVE_PREFIX = 'Comfyui_Minimax_h3_latent_Upscaler-6a4b191e8af583b7c097f564690325f91d18c2e2/'
UPSCALER_PATCHES = {'nodes/minimax_h3_latent_upscaler_2d.py', 'nodes/minimax_h3_latent_upscaler_3d.py'}


def _safe(root, relative, create=False):
    p = PurePosixPath(relative)
    if p.is_absolute() or not p.parts or any(x in ('.', '..') or ':' in x or '\\' in x for x in p.parts):
        raise StudioError('Небезопасный путь компонента.')
    current = root
    for part in p.parts[:-1]:
        current = current / part
        if create:
            try:
                current.mkdir()
            except FileExistsError:
                pass
        if current.exists() or current.is_symlink():
            info = current.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400 or not stat.S_ISDIR(info.st_mode):
                raise StudioError('Путь компонента содержит ссылку или не является папкой: ' + relative)
    target = root.joinpath(*p.parts)
    if target.is_symlink() or (target.exists() and getattr(target.lstat(), 'st_file_attributes', 0) & 0x400):
        raise StudioError('Файл компонента является ссылкой: ' + relative)
    return target


def _manifest(root):
    path = root / MANIFEST
    if not path.is_file():
        return None
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != MANIFEST_SHA256:
        raise StudioError('Манифест компонентов изменён. Обновите комплект Studio.')
    result = json.loads(data)
    if result.get('schema') != 1:
        raise StudioError('Неизвестный формат манифеста компонентов.')
    return result['packages']


class _Redirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        p = urlsplit(newurl)
        hosts = ('files.pythonhosted.org', 'huggingface.co', 'hf.co', 'xethub.hf.co', 'hf-cdn.com')
        if (p.scheme != 'https' or not p.hostname or
                not (p.hostname == 'codeload.github.com' or
                     any(p.hostname == h or p.hostname.endswith('.' + h) for h in hosts))):
            raise StudioError('Неизвестный адрес загрузки компонентов.')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _retryable_download_error(exc):
    # Certificate and other TLS failures must not be hidden by retries.
    if isinstance(exc, urllib.error.HTTPError):
        from .model_downloads import _transient_network_error
        return _transient_network_error(exc)
    if isinstance(exc, urllib.error.URLError):
        return _retryable_download_error(exc.reason)
    if isinstance(exc, (ssl.SSLEOFError, http.client.IncompleteRead, http.client.RemoteDisconnected)):
        return True
    from .model_downloads import _transient_network_error
    return _transient_network_error(exc)


def _copy_new(root, rel, source, cancel):
    target = _safe(root, rel, create=True)
    if target.exists():
        return
    # Commit a complete file without replacing a concurrently created file.
    fd, temp = tempfile.mkstemp(prefix='.studio-runtime-', suffix='.tmp', dir=target.parent)
    try:
        with os.fdopen(fd, 'wb') as out:
            while True:
                if cancel.is_set(): raise StudioError('Загрузка остановлена.')
                chunk = source.read(1024 * 1024)
                if not chunk: break
                out.write(chunk)
        _safe(root, rel)
        try:
            if os.name == 'nt':
                os.rename(temp, target)  # Windows rename fails if target exists.
            else:
                os.link(temp, target)
        except FileExistsError:
            pass
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def _apply_archive_patch(original, patch):
    parts = []
    cursor = 0
    previous_offset = -1
    for edit in patch['edits']:
        offset, remove, text = edit['offset'], edit['remove'], edit['text']
        if (type(offset) is not int or type(remove) is not int or not isinstance(text, str) or
                offset <= previous_offset or offset < cursor or remove < 0 or offset + remove > len(original)):
            raise StudioError('Некорректная правка компонента.')
        parts.extend((original[cursor:offset], text.encode('utf-8')))
        cursor = offset + remove
        previous_offset = offset
    parts.append(original[cursor:])
    result = b''.join(parts)
    if hashlib.sha256(result).hexdigest() != patch['sha256']:
        raise StudioError('Изменённый файл компонента не прошёл проверку.')
    return result


class RuntimePackages:
    def __init__(self, root, optional=False):
        self.optional = optional
        self.root = Path(root)
        self.lock = threading.RLock()
        self.cancel = threading.Event()
        self.thread = None
        self.state = {'status':'idle', 'bytes':0, 'total_bytes':0, 'message':''}

    def status(self):
        packages = ([MAXINE] if _manifest(self.root) is not None else None) if self.optional else _manifest(self.root)
        if packages is None:
            return dict(available=False, status='idle', packages=[], bytes=0, total_bytes=0, message='')
        rows = []
        for item in packages:
            missing = sum(not _safe(self.root, rel).exists() for rel in item['files'])
            rows.append(dict(name=item['name'], version=item['version'], bytes=item['size'] if missing else 0, missing_files=missing))
        with self.lock:
            state = dict(self.state)
        if state['status'] == 'idle':
            state['total_bytes'] = sum(x['bytes'] for x in rows)
        return dict(available=True, packages=rows, **state)

    def start(self, payload):
        if payload.get('confirmed') is not True:
            raise StudioError('Подтвердите загрузку компонентов.')
        packages = ([MAXINE] if _manifest(self.root) is not None else None) if self.optional else _manifest(self.root)
        if packages is None: raise StudioError('В этом комплекте загрузка компонентов не предусмотрена.', 404)
        with self.lock:
            if self.thread and self.thread.is_alive(): raise StudioError('Загрузка уже идёт.', 409)
            selected = [x for x in packages if any(not _safe(self.root, r).exists() for r in x['files'])]
            self.cancel.clear()
            self.state = dict(status='downloading' if selected else 'completed', bytes=0,
                              total_bytes=sum(x['size'] for x in selected), message='Загрузка компонентов…' if selected else 'Все компоненты уже на месте.')
            if selected:
                self.thread = threading.Thread(target=self._run, args=(selected,), daemon=True, name='studio-runtime-packages')
                self.thread.start()
        return self.status()

    def stop(self):
        with self.lock:
            if self.thread and self.thread.is_alive():
                self.cancel.set()
                self.state.update(status='cancelling', message='Останавливаем загрузку…')
        return self.status()

    def _run(self, packages):
        done = 0
        try:
            temp_root = _safe(self.root, 'runtime/tmp/runtime-packages', create=True)
            temp_root.mkdir(exist_ok=True)
            if temp_root.is_symlink() or getattr(temp_root.lstat(), 'st_file_attributes', 0) & 0x400:
                raise StudioError('Папка загрузки является ссылкой.')
            with tempfile.TemporaryDirectory(prefix='job-', dir=temp_root) as tmp:
                opener = urllib.request.build_opener(_Redirect())
                for item in packages:
                    if self.cancel.is_set(): raise StudioError('Загрузка остановлена.')
                    parsed = urlsplit(item['url'])
                    if not (item['url'] == MAXINE['url'] and item == MAXINE) and (parsed.scheme != 'https' or parsed.hostname not in ('files.pythonhosted.org', 'huggingface.co', 'codeload.github.com')):
                        raise StudioError('Неизвестный источник компонента.')
                    with self.lock: self.state['message'] = 'Скачиваем ' + item['name']
                    archive = Path(tmp) / item['filename']
                    request = urllib.request.Request(item['url'], headers={'Accept-Encoding':'identity'})
                    for attempt in range(3):
                        if self.cancel.is_set(): raise StudioError('Загрузка остановлена.')
                        digest = hashlib.sha256(); count = 0
                        with self.lock: self.state['bytes'] = done
                        try:
                            with opener.open(request, timeout=60) as response, archive.open('wb') as out:
                                read = getattr(response, 'read1', response.read)
                                while True:
                                    if self.cancel.is_set(): raise StudioError('Загрузка остановлена.')
                                    chunk = read(1024 * 1024)
                                    if not chunk: break
                                    count += len(chunk)
                                    if count > item['size']: raise StudioError('Источник вернул неверный размер компонента.')
                                    digest.update(chunk); out.write(chunk)
                                    with self.lock: self.state['bytes'] = done + count
                            break
                        except Exception as exc:
                            if attempt == 2 or self.cancel.is_set() or not _retryable_download_error(exc):
                                raise
                            with self.lock:
                                self.state.update(bytes=done, message='Повторяем загрузку ' + item['name'])
                            if self.cancel.wait(attempt + 1): raise StudioError('Загрузка остановлена.')
                    if count != item['size'] or digest.hexdigest() != item['sha256']:
                        raise StudioError('Компонент не прошёл проверку загрузки: ' + item['name'])
                    if item.get('archive_prefix') is not None:
                        archive_prefix = item['archive_prefix']
                        install_prefix = item.get('install_prefix')
                        allowed_pair = (archive_prefix, install_prefix) in (
                            (NODE_ARCHIVE_PREFIX, NODE_DESTINATION),
                            (UPSCALER_ARCHIVE_PREFIX, UPSCALER_DESTINATION),
                        )
                        if not allowed_pair or parsed.hostname != 'codeload.github.com':
                            raise StudioError('Неизвестный архив компонента.')
                        patches = item.get('patches', {})
                        if (not isinstance(patches, dict) or
                                (install_prefix == UPSCALER_DESTINATION and set(patches) != UPSCALER_PATCHES) or
                                (install_prefix != UPSCALER_DESTINATION and patches)):
                            raise StudioError('Неизвестные правки компонента.')
                        if not {install_prefix + path for path in patches}.issubset(item['files']):
                            raise StudioError('Файл правки отсутствует в списке компонента.')
                        with zipfile.ZipFile(archive) as z:
                            entries = []
                            patched = {}
                            for rel in item['files']:
                                if not rel.startswith(install_prefix):
                                    raise StudioError('Неизвестное назначение компонента.')
                                _safe(self.root, rel)
                                relative_path = rel[len(install_prefix):]
                                name = archive_prefix + relative_path
                                info = z.getinfo(name)
                                if info.is_dir() or info.external_attr >> 16 & 0o170000 == 0o120000:
                                    raise StudioError('Небезопасный файл в архиве.')
                                if relative_path in patches:
                                    patched[rel] = _apply_archive_patch(z.read(info), patches[relative_path])
                                entries.append((rel, info))
                            for rel, info in entries:
                                with (io.BytesIO(patched[rel]) if rel in patched else z.open(info)) as source:
                                    _copy_new(self.root, rel, source, self.cancel)
                    elif item['filename'].endswith('.whl'):
                        with zipfile.ZipFile(archive) as z:
                            for rel in item['files']:
                                prefix = next((p for p in DESTINATIONS if rel.startswith(p)), None)
                                if prefix is None: raise StudioError('Неизвестное назначение компонента.')
                                info = z.getinfo(rel[len(prefix):])
                                if info.is_dir() or info.external_attr >> 16 & 0o170000 == 0o120000:
                                    raise StudioError('Небезопасный файл в архиве.')
                                with z.open(info) as source: _copy_new(self.root, rel, source, self.cancel)
                    else:
                        with archive.open('rb') as source: _copy_new(self.root, item['files'][0], source, self.cancel)
                    done += item['size']
            with self.lock: self.state.update(status='completed', message='Компоненты готовы.')
        except Exception as exc:
            with self.lock:
                self.state.update(status='cancelled' if self.cancel.is_set() else 'error',
                                  message=str(exc) if isinstance(exc, StudioError) else 'Не удалось загрузить компоненты: ' + str(exc))
