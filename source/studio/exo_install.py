"""Opt-in local installation for the first-person editor.

No package manager, shell or global Python environment is modified. Only
pinned archives are extracted, into a private directory on the same volume.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path, PurePosixPath
import shutil
import stat
import tempfile
import threading
import time
import urllib.request
from urllib.parse import urlsplit
import zipfile

from . import exo_sources as pins
from .model_downloads import CATALOG, download_parallel
from .model_paths import resolve_model
from .storage import StudioError, atomic_json, read_json

_LOCK = threading.Lock()
_BUILD = '1-' + pins.REVISION[:12]
_BASE = {
    'base': ('Ref2VA INT8', 'minimax_h3_ref2va_pruned_int8_convrot.safetensors'),
    'qwen': ('Qwen3-VL 32B', 'qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors'),
    'vae': ('H3 Video VAE', 'minimax_h3_video_vae_fp16.safetensors'),
}
_FILES = {
    'turbo': ('Turbo LoRA · Ref2VA', pins.DMD),
    'pi3x': ('Pi3X', pins.PI_MODEL),
    'pi_config': ('Pi3X config', pins.PI_CONFIG),
    'ego': ('Ego LoRA', pins.EGO),
    'yolo': ('YOLO11m Pose', pins.YOLO),
}
_CODE = [('upstream', 'casual.zip', *pins.PACKAGE), *pins.WHEELS]


def _root(service):
    root = Path(service.store.root).resolve()
    home = (root / 'runtime/exo2ego').resolve()
    if not home.is_relative_to(root):
        raise StudioError('Недоступна локальная папка Exo2Ego.')
    return root, home


def _python(root, service):
    # Respect Studio's verified CUDA 12.8 recovery selection. Never execute
    # arbitrary binaries supplied in project data or an external ComfyUI path.
    selected = service.settings.get().get('python_path')
    if selected and (root / selected).resolve().is_relative_to(root / 'runtime/compat'):
        from .cuda_runtime import PROFILE, installed
        if (root / selected).resolve() == (root / 'runtime/compat' / PROFILE / 'python.exe').resolve():
            return installed(root)
    return root / 'MiniMaxRuntime/python_embeded/python.exe'


def _exists(path, size):
    try:
        return path.is_file() and path.stat().st_size == size
    except OSError:
        return False


def _models(service):
    root, home = _root(service)
    local = root / 'MiniMaxRuntime/ComfyUI'
    comfy = root / (service.settings.get().get('comfy_path') or local)
    for key, (title, name) in _BASE.items():
        category, _, size, sha = next(row for row in CATALOG if row[1] == name)
        dest = local / 'models' / category / name
        if not _exists(dest, size):
            found = resolve_model(comfy, category, name, studio_root=root)
            if found and _exists(found[1], size):
                dest = found[1]
        yield key, title, dest, category, None, size, sha
    for key, (title, (url, size, sha)) in _FILES.items():
        name = url.rsplit('/',1)[1]
        dest = home / 'models' / ('pi3x' if key.startswith('pi') else key) / name
        if key == 'turbo' and not _exists(dest, size):
            for folder in dict.fromkeys((comfy, local)):
                found = resolve_model(folder, 'loras', name, studio_root=root)
                if found and _exists(found[1],size):
                    dest = found[1]
                    break
        yield key, title, dest, 'exo2ego', url, size, sha


def _code_ready(folder):
    receipt = read_json(folder / 'install.json', {})
    if not isinstance(receipt,dict) or receipt.get('version') != _BUILD:
        return False
    return all((folder / x).is_file() for x in (
        'upstream/src/casual_exo2ego/lattice.py',
        'upstream/third_party/engine/pi3/models/pi3x.py',
        'upstream/third_party/h3/src/musubi_tuner/minimax_h3/model.py',
        'deps/av/__init__.py','deps/diffusers/__init__.py',
        'deps/huggingface_hub/__init__.py','deps/transformers/__init__.py',
        'deps/voluptuous/__init__.py','deps/loguru/__init__.py'))


def inspect_install(service):
    root, home = _root(service)
    items = []
    missing = []
    total = 0
    def add(key, name, size, ready):
        nonlocal total
        items.append(dict(id=key, name=name, bytes=size, installed=ready))
        if not ready:
            missing.append(key)
            total += size
    code = home / _BUILD
    code_ok = _code_ready(code)
    available = sum(n for _, f, _, n, _ in _CODE if not _exists(home/'downloads'/f, n))
    add('engine', 'Casual Exo2Ego · Python', available if not code_ok else sum(x[3] for x in _CODE), code_ok)
    for key, title, path, _, _, size, _ in _models(service):
        add(key, title, size, _exists(path, size))
    python = _python(root,service)
    if not python or not python.is_file():
        add('runtime', 'MiniMaxRuntime · Python', 0, False)
    consent = read_json(home/'accepted.json', {})
    accepted = isinstance(consent,dict) and consent.get('version') == _BUILD
    return dict(ready=not missing and accepted, items=items, bytes=total, missing=missing,
                accepted=accepted, terms=[dict(name=name, url=url) for name,url in pins.TERMS])


def _check(cancel):
    if cancel.is_set():
        raise StudioError('Установка остановлена. Скачанные компоненты сохранены.',409)


class _Redirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parts = urlsplit(newurl)
        if parts.scheme != 'https' or parts.netloc not in {
                'github.com','release-assets.githubusercontent.com','objects.githubusercontent.com',
                'codeload.github.com','huggingface.co','files.pythonhosted.org'}:
            raise StudioError('Неизвестный адрес загрузки компонента.')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _small(spec, path, cancel, progress):
    url, size, sha = spec
    path.parent.mkdir(parents=True,exist_ok=True)
    if _exists(path,size):
        with path.open('rb') as handle:
            if hashlib.file_digest(handle,'sha256').hexdigest() == sha:
                return
        # A bad cached package is repaired only after the new copy verifies.
    client = urllib.request.build_opener(_Redirect)
    for attempt in range(3):
        part = path.with_suffix(path.suffix+f'.{os.getpid()}.{time.monotonic_ns()}.tmp')
        try:
            digest = hashlib.sha256()
            with client.open(urllib.request.Request(url,headers={'User-Agent':'MiniMax-Studio-Exo2Ego'}),timeout=30) as data, part.open('xb') as f:
                while True:
                    _check(cancel)
                    chunk = data.read(512*1024)
                    if not chunk:break
                    if f.tell()+len(chunk)>size:raise StudioError('Источник изменил размер файла: '+path.name)
                    digest.update(chunk)
                    f.write(chunk)
                    progress(f.tell(),size)
                if f.tell()!=size or digest.hexdigest()!=sha:
                    raise StudioError('Не удалось подтвердить содержимое файла: '+path.name)
            _check(cancel)
            part.replace(path)
            return
        except (OSError, EOFError) as e:
            if attempt==2:
                raise StudioError('Не удалось скачать '+path.name+'. Проверьте сеть и продолжите установку.') from e
            cancel.wait(1+attempt)
        finally:
            part.unlink(missing_ok=True)


def _extract(archive, target, upstream, cancel):
    with zipfile.ZipFile(archive) as source:
        for record in source.infolist():
            _check(cancel)
            if record.is_dir():continue
            name = record.filename
            if upstream:
                prefix = 'casual_exo2ego-'+pins.REVISION+'/'
                if not name.startswith(prefix):raise StudioError('Неизвестная версия Exo2Ego.')
                name=name[len(prefix):]
                if not name.startswith(('src/', 'third_party/h3/', 'third_party/engine/EgoX/',
                                        'third_party/engine/pi3/', 'licenses/', 'LICENSE','configs/')):
                    continue
            path = PurePosixPath(name)
            if (not path.parts or path.is_absolute() or '..' in path.parts or '\\' in name or ':' in name
                    or stat.S_ISLNK(record.external_attr >> 16)):
                raise StudioError('Некорректный путь в архиве Exo2Ego.')
            dest=target.joinpath(*path.parts)
            dest.parent.mkdir(parents=True,exist_ok=True)
            with source.open(record) as r, dest.open('xb') as w:
                shutil.copyfileobj(r,w)


def _install_code(home, cancel, callback):
    code = home/_BUILD
    if _code_ready(code):return
    with tempfile.TemporaryDirectory(dir=home,prefix='stage-') as tmp:
        stage = Path(tmp)/'core'
        for key, filename, url, size, sha in _CODE:
            _check(cancel)
            title = 'Casual Exo2Ego' if key=='upstream' else key
            callback(title)
            path = home/'downloads'/filename
            _small((url,size,sha),path,cancel,lambda done,total:callback(f'{title} · {int(100*done/total)}%'))
            _extract(path, stage/('upstream' if key=='upstream' else 'deps'),key=='upstream',cancel)
        atomic_json(stage/'install.json',{'version':_BUILD})
        if not _code_ready(stage):
            raise StudioError('В скачанном комплекте отсутствует библиотека Exo2Ego.')
        _check(cancel)
        backup = Path(tmp)/'old'
        if code.exists():code.rename(backup)
        try:
            stage.rename(code)
        except Exception:
            if backup.exists():backup.rename(code)
            raise


def ensure_install(service,cancel,callback):
    if not _LOCK.acquire(blocking=False):
        raise StudioError('Установка компонентов уже выполняется.',409)
    try:
        root,home=_root(service)
        _check(cancel)
        python = _python(root,service)
        if not python or not python.is_file():
            raise StudioError('Завершите базовую настройку Studio перед установкой Exo2Ego.',409)
        home.mkdir(parents=True,exist_ok=True)
        if shutil.disk_usage(home).free < inspect_install(service)['bytes']+512*1024**2:
            raise StudioError('Для установки компонентов недостаточно места на диске.')
        atomic_json(home/'accepted.json',{'version':_BUILD,'terms':[url for _,url in pins.TERMS]})
        _install_code(home,cancel,callback)
        for key,title,path,category,url,size,sha in _models(service):
            _check(cancel)
            if _exists(path,size):continue
            if path.exists() or not path.resolve().is_relative_to(root):
                raise StudioError('Сохранён файл другого размера. Переместите его перед загрузкой: '+path.name)
            callback(title)
            before=time.monotonic()
            last=[before,0]
            def progress(done,total):
                now=time.monotonic()
                if now-last[0]>.65 or done>=total:
                    speed=max(0,done-last[1])/max(.001,now-last[0])/1024**2
                    callback(f'{title} · {100*done/max(1,total):.1f}% · {speed:.1f} MB/s')
                    last[:]=now,done
            if key in ('yolo','pi_config'):
                _small((url,size,sha),path,cancel,progress)
            else:
                download_parallel((category,path.name,size,sha),path,cancel,progress,threads=16,url=url)
        if not inspect_install(service)['ready']:
            raise StudioError('Проверка компонентов не пройдена. Продолжите установку.',409)
    finally:
        _LOCK.release()


def runtime_env(service):
    root,home=_root(service)
    if not inspect_install(service)['ready']:
        raise StudioError('Сначала установите компоненты режима «Глазами героя».',409)
    code=home/_BUILD
    models={key:path for key,_,path,*_ in _models(service)}
    cache=home/'cache'
    python = _python(root,service)
    if not python or not python.is_file():
        raise StudioError('Восстановите комплект CUDA в настройках Studio.',409)
    values=dict(EXO_PYTHON=python,EXO_DEPS=code/'deps',EXO_UPSTREAM=code/'upstream',
                EXO_PI3X=models['pi3x'].parent,EXO_EGO=models['ego'],EXO_BASE=models['base'],
                EXO_TURBO=models['turbo'],EXO_YOLO=models['yolo'],EXO_VAE=models['vae'],
                EXO_QWEN=models['qwen'],HF_HOME=cache/'hub',TORCH_HOME=cache/'torch',
                TRITON_CACHE_DIR=cache/'triton',TORCHINDUCTOR_CACHE_DIR=cache/'inductor',
                NUMBA_CACHE_DIR=cache/'numba',CUDA_CACHE_PATH=cache/'cuda')
    return {key:str(value) for key,value in values.items()}
