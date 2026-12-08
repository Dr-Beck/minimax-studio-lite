"""Best-effort preparation of the same bytecode files CPython uses at engine startup."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import py_compile
import shutil
import subprocess
import sys
import threading
import uuid

_lock = threading.Lock()
_jobs = {}
_RESERVE = 256 * 1024 * 1024


def _read(path):
    try:
        data = json.loads(path.read_text(encoding='utf8'))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(path, value):
    tmp = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    try:
        tmp.write_text(json.dumps(value, separators=(',', ':')), encoding='utf8')
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _signature(root, python, comfy):
    # This digest only keys the local refresh decision.
    # No tree walk on ordinary launches. The interpreter also checks individual
    # source hashes on import, including same-size edits in the same second.
    items = [str(root), str(python), str(comfy)]
    for path in (root/'VERSION', root/'DISTRIBUTION_VERSION', python,
                 python.parent/'python313._pth', python.parent/'installed.json',
                 root/'studio/engine_cache.py', root/'studio/engine_cache_modules.py',
                 comfy/'main.py', root/'engine/custom_nodes',
                 root/'MiniMaxRuntime/python_embeded/Lib/site-packages'):
        try:
            st = path.stat()
            items.append((st.st_size, st.st_mtime_ns))
        except OSError:
            items.append(None)
    return hashlib.sha256(json.dumps(items).encode()).hexdigest()


def schedule(root, python, comfy, *, refresh=False):
    """Coalesce requests. Launch, disk checks and compilation stay off the UI thread."""
    try:
        root = Path(root).absolute()
        request = (root / python, root / comfy)
        with _lock:
            job = _jobs.get(root)
            if job is not None:
                if job['active'] != request or refresh or job['cancel'].is_set():
                    job['next'] = (request, refresh or bool(job['next'] and job['next'][1]))
                return
            job = dict(active=None, next=(request, refresh), cancel=threading.Event())
            _jobs[root] = job
            try:
                threading.Thread(target=_run, args=(root, job), daemon=True,
                                 name='studio-engine-cache').start()
            except Exception:
                _jobs.pop(root, None)
    except Exception:
        # Installation and engine readiness must never depend on this optimization.
        return


def stop(root):
    with _lock:
        job = _jobs.get(Path(root).absolute())
        if job:
            job['next'] = None
            job['cancel'].set()


def _run(root, job):
    while True:
        with _lock:
            if not job['next']:
                _jobs.pop(root, None)
                return
            (python, comfy), refresh = job['next']
            cancel = threading.Event()
            job.update(active=(python, comfy), next=None, cancel=cancel)
        try:
            _prepare(root.resolve(), python.resolve(), comfy.resolve(), refresh, cancel)
        except Exception:
            # Missing runtime, disk or permissions: normal imports still work.
            continue


def _prepare(root, python, comfy, refresh, cancel):
    from .engine import _engine_python_flags, local_environment
    if cancel.is_set() or not python.is_file() or not (comfy/'main.py').is_file():
        return
    env = local_environment(root)
    flags = _engine_python_flags(root, python, env)
    if flags == ['-B']:
        return
    cache = Path(env['PYTHONPYCACHEPREFIX'])/'engine'
    cache.mkdir(parents=True, exist_ok=True)
    state = cache/('prepared-' + python.parent.name + '.json')
    signature = _signature(root, python, comfy)
    if not refresh and _read(state).get('ready') == signature:
        return
    if cancel.is_set():
        return
    # The target interpreter supplies its own magic number and import paths.
    # -B keeps incidental helper imports out of the cache. py_compile still writes.
    code = ('import sys; sys.path.insert(0,sys.argv[1]); '
            'from studio.engine_cache import _worker; _worker(*sys.argv[1:])')
    args = [str(python), '-B', '-s', *flags, '-c', code, str(root), str(comfy),
            str(state), signature]
    creation = getattr(subprocess, 'CREATE_NO_WINDOW', 0) | getattr(subprocess, 'BELOW_NORMAL_PRIORITY_CLASS', 0)
    with subprocess.Popen(args, cwd=root, env=env, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL, creationflags=creation) as child:
        while child.poll() is None:
            if cancel.wait(.15):
                child.stdin.close()
                break


def _sources(root, comfy):
    from .engine_cache_modules import MODULES
    bases = dict(studio=[root/'studio'], nodes=[root/'engine/custom_nodes'], comfy=[comfy],
                 packages=[Path(p) for p in sys.path if Path(p).name.lower() == 'site-packages'])
    for group, directory, names in MODULES:
        for base in bases[group]:
            folder = base/directory
            if not folder.is_dir():
                continue
            for name in names.split():
                src = folder/(name + '.py')
                if src.is_file():
                    yield src


def _compile(src, dest, expected=None):
    # A timestamp-only hit can be stale after a fast update of a same-sized file.
    # Use checked hashes so CPython itself validates the source on every import.
    if dest.is_file():
        data = dest.read_bytes()
        header = data[:16]
        digest = hashlib.sha256(data).hexdigest()
        if (header[:4] == importlib.util.MAGIC_NUMBER and header[4:8] == b'\x03\0\0\0'
                and header[8:] == importlib.util.source_hash(src.read_bytes())
                and len(data) > 16 and (expected is None or digest == expected)):
            return False, digest
    py_compile.compile(str(src), cfile=str(dest), doraise=True,
                       invalidation_mode=py_compile.PycInvalidationMode.CHECKED_HASH)
    return True, hashlib.sha256(dest.read_bytes()).hexdigest()


def _prune(cache, previous, current):
    # Only retire previously managed bytecode. Never follow a redirected directory
    # out of this disposable cache, or touch arbitrary user files and models.
    for rel in set(previous).difference(current):
        path = cache/rel
        if not path.name.endswith('.' + sys.implementation.cache_tag + '.pyc'):
            continue
        if path.resolve().is_relative_to(cache.resolve()) and not path.is_symlink():
            path.unlink(missing_ok=True)


def _build(cache, state, signature, sources, cancelled):
    previous = _read(state).get('files', {})
    if not isinstance(previous, dict):
        previous = dict.fromkeys(previous)
    # A cancelled refresh must be retried even when the version did not change.
    _save(state, dict(ready=None, files=previous))
    files = {}
    written = errors = 0
    for src in sources:
        if cancelled.is_set():
            return
        if len(files) % 64 == 0 and shutil.disk_usage(cache).free < _RESERVE:
            return
        dest = Path(importlib.util.cache_from_source(str(src)))
        rel = dest.relative_to(cache).as_posix()
        try:
            changed, files[rel] = _compile(src, dest, previous.get(rel))
            written += int(changed)
        except (OSError, ValueError, py_compile.PyCompileError):
            errors += 1
    if cancelled.is_set() or (not files and not errors):
        return
    if not errors:
        _prune(cache, previous, files)
    _save(state, dict(ready=signature if not errors else None, written=written, errors=errors,
                      files=(previous | files) if errors else files))


def _worker(root, comfy, state, signature):
    cache = Path(sys.pycache_prefix)
    cancelled = threading.Event()

    def watch_parent():
        # EOF covers both normal cancellation and an interrupted installation.
        try:
            os.read(sys.stdin.fileno(), 1)
        finally:
            cancelled.set()

    threading.Thread(target=watch_parent, daemon=True).start()
    with (cache/'prepare.lock').open('a+b') as lock:
        if os.name == 'nt':
            import msvcrt
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        _build(cache, Path(state), signature, _sources(Path(root), Path(comfy)), cancelled)
