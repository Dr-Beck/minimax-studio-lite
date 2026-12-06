"""Build an independent Windows CPython 3.13 CUDA 12.8 runtime beside Studio.

Keep model files and the original engine untouched. A new runtime is visible
only after all pinned wheels have been verified and extracted successfully.
"""
import hashlib
import errno
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import shutil
import stat
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
import uuid
import zipfile

from .download_files import verified, space_needed
from .download_network import DownloadHTTPS
from .storage import StudioError

PROFILE = 'cu128-py313-v1'
TORCH = 'https://download-r2.pytorch.org/whl/cu128/'
WHEELS = (
    ('torch', TORCH+'torch-2.11.0%2Bcu128-cp313-cp313-win_amd64.whl',
     2753196039, '6f367e62fd81b75cdf23ca4b75ced834d2db2cf98d1588ac935bde345de9de23'),
    ('torchvision', TORCH+'torchvision-0.26.0%2Bcu128-cp313-cp313-win_amd64.whl',
     9649962, '0232cb219927a52d6c98ff202f32d1cdf4802c2195a85fc1f1a0c1b0b4983a4d'),
    ('torchaudio', TORCH+'torchaudio-2.11.0%2Bcu128-cp313-cp313-win_amd64.whl',
     1671595, 'd7a8f9c8d97e00658b3a867dd639847a1a06191fefe6cd96030cc955cf054cd0'),
    ('sageattention', 'https://github.com/Comfy-Org/wheels/releases/download/sageattention-latest/'
     'sageattention-2.2.0%2Bcu128torch2.11-cp313-cp313-win_amd64.whl',
     21508184, '231a35c0c0fffe17aaa28380b8fb7d734bfae9848519b41afb3f12a43c98d149'),
    ('triton', 'https://files.pythonhosted.org/packages/2e/69/7579a5da5d8c5372711bb4b99a185ad35eae6c7549d85b9f75171e06832b/'
     'triton_windows-3.6.0.post26-cp313-cp313-win_amd64.whl',
     47402101, '033f3d50c6a0e4539a3ccfa042304dbf76bf79155f382f9c09d010323d5a9a32'),
)
TOTAL = sum(row[2] for row in WHEELS)
_LOCK = threading.Lock()
_HOSTS = {'download-r2.pytorch.org','download.pytorch.org','github.com',
          'release-assets.githubusercontent.com','objects.githubusercontent.com','files.pythonhosted.org'}


class _Redirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        url = urllib.parse.urlsplit(newurl)
        if url.scheme != 'https' or url.hostname not in _HOSTS or url.username or url.port not in (None,443):
            raise StudioError('Неизвестный источник библиотек CUDA.')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _safe(path):
    if path.resolve() != path or (path.exists() and getattr(path.lstat(), 'st_file_attributes', 0) & 0x400):
        raise StudioError('Путь совместимого окружения содержит ссылку.')
    return path


def _base(root):
    return _safe(_safe(Path(root).resolve()/'runtime')/'compat')


def _complete(dest):
    pinned = {name:sha for name, _, _, sha in WHEELS}
    if json.loads((dest/'installed.json').read_text(encoding='utf8')) != pinned:
        return False
    files = ['python.exe','python313._pth','python313.dll','python313.zip','libs/python313.lib',
             'Include/Python.h','Lib/site-packages/studio_shared.pth',
             'Lib/site-packages/torch/lib/cudart64_12.dll','Lib/site-packages/torch/lib/torch_cuda.dll',
             'Lib/site-packages/triton/_C/libtriton.pyd','Lib/site-packages/comfy_kitchen/__init__.py']
    files.extend('Lib/site-packages/'+name+'/__init__.py' for name, *_ in WHEELS)
    return all((dest/name).is_file() and (dest/name).stat().st_size for name in files)


def installed(root):
    try:
        dest = _safe(_base(root)/PROFILE)
        if _complete(dest):
            return dest/'python.exe'
    except (OSError, ValueError, StudioError):
        pass
    return None


def _check(cancel):
    if cancel.is_set():
        raise InterruptedError('Подготовка приостановлена. Скачанные части сохранены.')


def _space(path, amount):
    free = shutil.disk_usage(path).free
    if amount > free:
        raise StudioError(f'Для подготовки CUDA 12.8 освободите ещё {(amount-free)/1e9:.2f} ГБ на диске Studio и повторите попытку. Скачанные части сохранятся.')


def _allocated(size):
    return ((size+4095)//4096)*4096


def _unpacked(paths, original):
    total = 0
    for path in paths:
        with zipfile.ZipFile(path) as archive:
            total += sum(_allocated(item.file_size) for item in archive.infolist())
    total += sum(_allocated(f.stat().st_size) for f in original.iterdir() if f.is_file())
    for folder in ('Include','libs'):
        total += sum(_allocated(f.stat().st_size) for f in (original/folder).rglob('*') if f.is_file())
    total += sum(_allocated(f.stat().st_size) for f in _kitchen_files(original/'Lib/site-packages/comfy_kitchen'))
    return total


def _matches(path, size, sha, cancel):
    if not path.is_file() or path.stat().st_size != size:
        return False
    digest = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(4*1024**2), b''):
            _check(cancel)
            digest.update(block)
    return digest.hexdigest() == sha


def _fetch(base, cancel, progress):
    cache = _safe(base/'downloads')
    cache.mkdir(exist_ok=True)
    client = urllib.request.build_opener(urllib.request.ProxyHandler({}), _Redirect(), DownloadHTTPS())
    done, paths = 0, []
    for name, url, size, sha in WHEELS:
        _check(cancel)
        path = _safe(cache/(sha+'.whl'))
        def report(n, _):
            progress(done+n, TOTAL, 'CUDA 12.8 · '+name)
        if not _matches(path, size, sha, cancel):
            if path.is_file():
                path.unlink()  # Only a damaged, content-addressed cache entry.
            _space(cache, space_needed(path, size))
            verified(url, path, size, sha, cancel, report, client, workers=16, retries=6)
        report(size, size)
        done += size
        paths.append(path)
    return paths


def _extract(wheel, site, cancel):
    # Pinned binary wheels install directly into site-packages. Never invoke
    # setup scripts, follow links, or let a wheel overwrite another package.
    with zipfile.ZipFile(wheel) as archive:
        if sum(f.file_size for f in archive.infolist()) > 12*1024**3:
            raise StudioError('Слишком большой архив библиотек.')
        for item in archive.infolist():
            _check(cancel)
            name = item.filename
            parts = PurePosixPath(name).parts
            if (not parts or name.startswith('/') or '\\' in name or ':' in name or
                    any(p in ('.','..') or p.rstrip(' .') != p or
                        (os.path.isreserved(p) if hasattr(os.path,'isreserved') else PureWindowsPath(p).is_reserved())
                        for p in parts) or
                    stat.S_ISLNK(item.external_attr >> 16)):
                raise StudioError('Некорректный путь в пакете библиотек.')
            if item.is_dir():
                continue
            if parts[0].endswith('.data'):
                if len(parts) < 3 or parts[1] not in ('purelib','platlib'):
                    raise StudioError('Неподдерживаемый формат пакета библиотек.')
                parts = parts[2:]
            dest = site.joinpath(*parts)
            dest.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(item) as src, dest.open('xb') as out:
                for chunk in iter(lambda: src.read(2*1024**2), b''):
                    _check(cancel)
                    out.write(chunk)


def _kitchen_files(source):
    # The shipped CUDA extension embeds CUDA 13. Some H3 operations check
    # extension presence directly even when Comfy disables its registry entry.
    # Keep the same package's portable implementations (Triton and eager).
    for path in source.rglob('*'):
        if path.is_file() and path.suffix.lower() in ('.py','.json','.h','.cuh'):
            yield _safe(path)


def _copy_kitchen(original, site):
    source = original/'Lib/site-packages/comfy_kitchen'
    for path in _kitchen_files(source):
        target = site/'comfy_kitchen'/path.relative_to(source)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)


def _short(path):
    if os.name == 'nt' and not str(path).isascii():
        import ctypes
        buf = ctypes.create_unicode_buffer(32768)
        if ctypes.windll.kernel32.GetShortPathNameW(str(path), buf, len(buf)) and buf.value.isascii():
            return Path(buf.value)
    return path


def configure_process():
    # Only this child process owns these overrides. Don't let a system CUDA
    # toolkit override Triton's matching assembler, headers or import library.
    prefix = Path(sys.prefix)
    if prefix.name != PROFILE or not (prefix/'installed.json').is_file():
        return
    tools = _short(prefix/'Lib/site-packages/triton/backends/nvidia')
    assembler = tools/'bin/ptxas.exe'
    keys = ('TRITON_PTXAS_PATH','TRITON_PTXAS.EXE_PATH','TRITON_PTXAS_BLACKWELL_PATH',
            'TRITON_PTXAS_BLACKWELL.EXE_PATH')
    for key in keys:
        os.environ.pop(key,None)
    if assembler.is_file():
        os.environ.update(CUDA_PATH=str(tools), CUDA_HOME=str(tools))
    for key in ('TRITON_CACHE_DIR','TORCHINDUCTOR_CACHE_DIR'):
        if os.environ.get(key):
            os.environ[key] = str(Path(os.environ[key])/PROFILE)
    # Native getenv interprets Windows ANSI bytes as UTF-8. Use the Python
    # descriptors even on volumes without 8.3 names. The descriptors also
    # export their values, so remove any non-ASCII copies afterwards.
    cache = os.environ.get('TRITON_CACHE_DIR')
    if cache and not cache.isascii():
        os.environ.pop('TRITON_CACHE_DIR')
    import triton
    if cache:
        triton.knobs.cache.dir = cache
    if assembler.is_file():
        triton.knobs.nvidia.ptxas = str(assembler)
        triton.knobs.nvidia.ptxas_blackwell = str(assembler)
        if str(assembler).isascii():
            os.environ.update({key:str(assembler) for key in keys})
    for key in (*keys,'TRITON_CACHE_DIR'):
        if not os.environ.get(key,'').isascii():
            os.environ.pop(key,None)


def _python(root, dest):
    original = root/'MiniMaxRuntime/python_embeded'
    for f in original.iterdir():
        if f.is_file() and (f.suffix.lower() in ('.exe','.dll','.pyd') or f.name in ('python313.zip','LICENSE.txt')):
            shutil.copyfile(f, dest/f.name)
    for folder in ('Include','libs'):
        shutil.copytree(original/folder, dest/folder)
    site = dest/'Lib/site-packages'
    site.mkdir(parents=True)
    _copy_kitchen(original, site)
    # Resolve after relocation. addsitedir processes the original installation's
    # .pth files (including MiniMax compatibility shims) behind the new wheels.
    (dest/'python313._pth').write_text(
        '../../../MiniMaxRuntime/ComfyUI\npython313.zip\n.\nLib/site-packages\nimport site\n', encoding='ascii')
    (site/'studio_shared.pth').write_text(
        "import site,sys,os; site.addsitedir(os.path.normpath(os.path.join(sys.prefix, '../../../MiniMaxRuntime/python_embeded/Lib/site-packages')))\n",
        encoding='ascii')
    return site


def _rename(src, dest):
    # Windows may briefly keep a just-written DLL open for inspection.
    for delay in (0, .08, .2, .4, .8, 1.6):
        if delay:
            time.sleep(delay)
        try:
            src.rename(dest)
            return
        except OSError as exc:
            if getattr(exc,'winerror',None) not in (5,32,33) or delay == 1.6:
                raise


def _activate(stage, dest):
    backup = None
    if dest.exists():
        _safe(dest)
        if not dest.is_dir():
            raise StudioError('Путь совместимого окружения занят файлом.')
        # Never traverse a junction or move a redirected user directory.
        for directory, folders, files in os.walk(dest, onerror=_raise):
            for name in folders+files:
                st = (Path(directory)/name).lstat()
                if stat.S_ISLNK(st.st_mode) or getattr(st,'st_file_attributes',0) & 0x400:
                    raise StudioError('В папке совместимого окружения обнаружена ссылка.')
        backup = dest.with_name(PROFILE+'-backup-'+uuid.uuid4().hex)
        _rename(dest,backup)
    try:
        _rename(stage,dest)
    except OSError:
        if backup is not None:
            _rename(backup,dest)
        raise


def _raise(exc):
    raise exc


def install(root, cancel, progress, *, repair=False):
    try:
        return _install(root, cancel, progress, repair)
    except OSError as exc:
        if exc.errno == errno.ENOSPC or getattr(exc, 'winerror', None) == 112:
            raise StudioError('На диске Studio закончилось место. Освободите место и повторите подготовку. Скачанные части сохранятся.') from exc
        raise


def _install(root, cancel, progress, repair):
    root = Path(root).resolve()
    with _LOCK:
        current = installed(root)
        if current and not repair:
            progress(TOTAL, TOTAL, 'CUDA 12.8')
            return current
        base = _base(root)
        base.mkdir(parents=True, exist_ok=True)
        dest = _safe(base/PROFILE)
        paths = _fetch(base, cancel, progress)
        _space(base, _unpacked(paths, root/'MiniMaxRuntime/python_embeded'))
        with tempfile.TemporaryDirectory(prefix='.build-', dir=base) as temp:
            stage = Path(temp)/'python'
            stage.mkdir()
            site = _python(root, stage)
            for path, (name, *_) in zip(paths, WHEELS):
                progress(TOTAL, TOTAL, 'CUDA 12.8 · распаковка '+name)
                _extract(path, site, cancel)
            _check(cancel)
            (stage/'installed.json').write_text(json.dumps({n:h for n,_,_,h in WHEELS}), encoding='utf8')
            if not _complete(stage):
                raise StudioError('Не все библиотеки CUDA 12.8 распаковались. Повторите подготовку.')
            _activate(stage, dest)
        current = installed(root)
        if not current:
            raise StudioError('Не все библиотеки CUDA 12.8 установились.')
        for path in paths:
            try:
                path.unlink()  # Verified archives can be fetched again after a successful install.
            except OSError:
                pass
        return current
