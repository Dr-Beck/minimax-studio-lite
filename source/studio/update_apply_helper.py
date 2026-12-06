"""Independent startup helper: verify, apply and roll back if startup fails."""
import base64
import ctypes
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import uuid

from . import patch_installer, update_download, update_trust


class RetryDownload(RuntimeError):
    pass


class _ProgressWindow:
    """Small independent window; the launcher itself must exit for replacement."""
    def __init__(self):
        self.window = None
        self.started = threading.Event()
        self.thread = threading.Thread(target=self._show, daemon=True, name='update-progress')
        self.thread.start()
        self.started.wait(2)

    def _show(self):
        from ctypes import wintypes
        user = ctypes.WinDLL('user32', use_last_error=True)
        user.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                         ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                         wintypes.HWND, wintypes.HANDLE, wintypes.HINSTANCE, ctypes.c_void_p]
        user.CreateWindowExW.restype = wintypes.HWND
        user.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
        user.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
        user.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
        try:
            self.window = user.CreateWindowExW(0x00000008, 'STATIC', 'MiniMax Studio',
                0x10000000 | 0x00C00000, 0x80000000, 0x80000000, 440, 105, None, None, None, None)
            if self.window:
                user.CreateWindowExW(0, 'STATIC', 'Устанавливаем проверенное обновление.\nStudio откроется автоматически.',
                    0x50000000, 20, 15, 390, 50, self.window, None, None, None)
            self.started.set()
            message = wintypes.MSG()
            while self.window and user.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
                user.TranslateMessage(ctypes.byref(message)); user.DispatchMessageW(ctypes.byref(message))
        finally:
            self.started.set()

    def close(self):
        if self.window:
            user = ctypes.WinDLL('user32', use_last_error=True)
            user.PostMessageW.argtypes = [ctypes.wintypes.HWND, ctypes.wintypes.UINT, ctypes.wintypes.WPARAM, ctypes.wintypes.LPARAM]
            user.PostMessageW(self.window, 0x0010, 0, 0)  # WM_CLOSE


def _read(path, default=None):
    try: return json.loads(Path(path).read_text(encoding='utf-8-sig'))
    except FileNotFoundError: return default


def _write(path, value):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name+'.tmp-'+uuid.uuid4().hex)
    try:
        with temp.open('w', encoding='utf-8') as stream:
            json.dump(value, stream, ensure_ascii=False)
            stream.flush()
            os.fsync(stream.fileno())
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def _wait_owner(pid, ready_signal):
    from ctypes import wintypes
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.OpenProcess(0x100000, False, pid)
    if not handle: raise RuntimeError('Не удалось подтвердить процесс запуска Studio.')
    try:
        ready_signal.write_text('ready', encoding='ascii')
        if kernel.WaitForSingleObject(handle, 30000) != 0:
            raise RuntimeError('Запускающая Studio не завершилась.')
    finally: kernel.CloseHandle(handle)


def _verified_archive(path, spec):
    if not path.is_file() or path.stat().st_size != spec['bytes']:
        raise ValueError('Размер сохранённого обновления не совпадает с подписанным.')
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda:stream.read(1024*1024),b''): digest.update(chunk)
    if digest.hexdigest() != spec['sha256']:
        raise ValueError('SHA-256 сохранённого обновления не совпадает с подписанным.')


def _cleanup_extracts(state_dir):
    # Only unique work directories created by this helper; never follow links.
    for path in state_dir.glob('extract-*'):
        try:
            uuid.UUID(hex=path.name.removeprefix('extract-'))
            if path.parent.resolve() != state_dir.resolve() or path.is_symlink() or getattr(path, 'is_junction', lambda:False)():
                continue
            if path.is_dir(): shutil.rmtree(path)
        except (ValueError, OSError):
            continue


def _rollback(root, backup):
    receipt = _read(backup/'receipt.json', {})
    if receipt.get('state') not in ('prepared', 'applied') or not isinstance(receipt.get('files'), list):
        raise RuntimeError('Не найден подтверждённый журнал отката.')
    patch_installer.ensure_idle(root)
    for name, existed in reversed(receipt['files']):
        target = patch_installer.safe(root, name)
        if existed:
            source = patch_installer.safe(backup, 'files/'+name)
            if not source.is_file(): raise RuntimeError('Неполная резервная копия: '+name)
            target.parent.mkdir(parents=True, exist_ok=True)
            staged = target.with_name(target.name+'.rollback-'+uuid.uuid4().hex)
            try:
                shutil.copy2(source, staged)
                staged.replace(target)
            finally:
                staged.unlink(missing_ok=True)
        else:
            target.unlink(missing_ok=True)
    receipt['state'] = 'rolled-back'
    _write(backup/'receipt.json', receipt)


def apply(root, owner_pid, nonce, arguments):
    root = Path(root).resolve()
    state_dir = root/'runtime/auto-update'
    ready = state_dir/'ready.json'
    original_args = [x for x in arguments if x not in ('--skip-auto-update',)]
    launched = None
    backup = None
    payload = None
    owner_exited = False
    mutex = None
    progress_window = None
    display = Path(os.environ.get('MINIMAX_UPDATE_DISPLAY', '.')).resolve()
    import re
    if display.parent != state_dir or not re.fullmatch('display-[a-f0-9]{32}',display.name):
        display = None
    def show(stage,version=None):
        if display:
            try: _write(display/'status.json',dict(state=stage,version=version))
            except OSError: pass
    try:
        from ctypes import wintypes
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
        kernel.CreateMutexW.restype = wintypes.HANDLE
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        mutex_name = 'Local\\MiniMaxStudioUpdate-' + hashlib.sha256(str(root).lower().encode('utf-8')).hexdigest()
        mutex = kernel.CreateMutexW(None, True, mutex_name)
        if not mutex: raise ctypes.WinError(ctypes.get_last_error())
        if ctypes.get_last_error() == 183:
            (state_dir/('helper-ready-'+nonce)).write_text('busy', encoding='ascii')
            return
        ready_signal = state_dir/('helper-ready-'+nonce)
        cancel_signal = state_dir/('helper-cancel-'+nonce)
        _wait_owner(owner_pid, ready_signal)
        owner_exited = True
        ready_signal.unlink(missing_ok=True)
        if cancel_signal.exists():
            cancel_signal.unlink(missing_ok=True)
            return
        if display:
            show('installing', (_read(ready,{}) or {}).get('version'))
        else:
            progress_window = _ProgressWindow()
        _cleanup_extracts(state_dir)
        transaction_path = state_dir/'transaction.json'
        transaction = _read(transaction_path, {})
        if transaction:
            relative = transaction.get('backup', '')
            if not isinstance(relative, str) or not relative.startswith('runtime/update-backups/'):
                raise ValueError('Некорректный журнал восстановления обновления.')
            _rollback(root, patch_installer.safe(root, relative))
            transaction_path.unlink(missing_ok=True)
            if ready.exists(): ready.rename(state_dir/('rejected-'+uuid.uuid4().hex+'.json'))
            _write(state_dir/'last-result.json', {'status':'rejected', 'version':transaction.get('version'),
                                                   'sha256':transaction.get('sha256'),
                                                   'message':'Незавершённое обновление отменено после аварийного выхода.'})
            subprocess.Popen([str(root/'MiniMax Studio.exe'), '--skip-auto-update', *original_args],
                             cwd=root, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            return
        config = _read(root/'data/auto-update.json', {}) or {}
        if config.get('enabled', True) is False:
            raise RuntimeError('Автоматическое обновление выключено.')
        state = _read(ready, {})
        raw = base64.b64decode(state['envelope'], validate=True)
        build = _read(root/'BUILD.json', {})
        payload = update_trust.validate(raw, current_version=build['version'], edition=build['edition'])
        if update_trust._version(payload['version']) <= update_trust._version(build['version']):
            ready.unlink(missing_ok=True)
            raise RuntimeError('Установлена актуальная версия.')
        expected_name = payload['version']+'-'+payload['archive']['sha256']+'.zip'
        if state.get('archive') != expected_name or state.get('version') != payload['version']:
            raise ValueError('Подготовлен другой архив обновления.')
        archive = state_dir/'archives'/expected_name
        if not archive.is_file():
            ready.unlink(missing_ok=True)
            _write(state_dir/'check-needed.json', {'schema':1})
            raise RetryDownload('Подготовленный архив недоступен; будет скачан повторно.')
        try:
            _verified_archive(archive, payload['archive'])
        except ValueError:
            archive.rename(archive.with_name(archive.name+'.invalid-'+uuid.uuid4().hex))
            ready.unlink(missing_ok=True)
            _write(state_dir/'check-needed.json', {'schema':1})
            raise RetryDownload('Повреждённый архив изолирован; будет скачан повторно.')
        if (_read(root/'data/auto-update.json', {}) or {}).get('enabled', True) is False:
            raise RuntimeError('Автоматическое обновление выключено.')
        patch_installer.ensure_idle(root)
        stage = state_dir/('extract-'+uuid.uuid4().hex)
        try:
            package = update_download.extract(archive, stage)
            spec = _read(package/'patch.json', {})
            if (spec.get('format') != 'cumulative-verified' or spec.get('app_version') != payload['version']
                    or spec.get('minimum_version') != payload['minimum_version'] or build['edition'] not in spec.get('editions', [])):
                raise ValueError('Патч не соответствует подписанному манифесту.')
            def on_backup(path):
                relative = Path(path).resolve().relative_to(root).as_posix()
                runner_path = Path(__file__).resolve().parents[1]
                runner = runner_path.relative_to(root).as_posix() if runner_path.is_relative_to(root) else None
                _write(transaction_path, {'schema':1, 'backup':relative, 'version':payload['version'],
                                           'sha256':payload['archive']['sha256'],
                                           'runner':runner})
            result = patch_installer.apply(package, root, on_backup=on_backup)
            backup = Path(result['backup']).resolve()
        finally:
            if stage.exists(): shutil.rmtree(stage)
        nonce = uuid.uuid4().hex
        health = state_dir/('health-'+nonce+'.json')
        show('launching',payload['version'])
        launched = subprocess.Popen([str(root/'MiniMax Studio.exe'), '--auto-update-health', nonce, *original_args],
                                   cwd=root, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        deadline = time.monotonic()+90
        while time.monotonic() < deadline:
            if health.is_file():
                try: report = _read(health, {})
                except (OSError, ValueError): report = {}
                if report.get('nonce') == nonce and report.get('version') == payload['version']:
                    health.unlink(missing_ok=True); ready.unlink(missing_ok=True); transaction_path.unlink(missing_ok=True)
                    _write(state_dir/'last-result.json', {'status':'applied','version':payload['version']})
                    return
            if launched.poll() is not None: break
            time.sleep(.25)
        if launched.poll() is None:
            launched.terminate(); launched.wait(timeout=20)
        _rollback(root, backup)
        backup = None
        transaction_path.unlink(missing_ok=True)
        raise RuntimeError('Новая версия не подтвердила запуск; восстановлена прежняя.')
    except Exception as exc:
        if not owner_exited:
            return  # The original launcher still owns startup.
        transaction_path = state_dir/'transaction.json'
        if backup is None and transaction_path.exists():
            try:
                transaction = _read(transaction_path, {})
                relative = transaction.get('backup', '')
                if not isinstance(relative, str) or not relative.startswith('runtime/update-backups/'):
                    raise ValueError('Некорректный журнал восстановления обновления.')
                _rollback(root, patch_installer.safe(root, relative))
                transaction_path.unlink(missing_ok=True)
            except Exception as rollback_error:
                _write(state_dir/'last-result.json', {'status':'rollback_failed','message':str(rollback_error)})
                return
        # Do not retry the same broken release at each launch. Busy/disabled
        # installations keep their staged update for a later ordinary launch.
        if backup is not None:
            try: _rollback(root, backup)
            except Exception as rollback_error:
                _write(state_dir/'last-result.json', {'status':'rollback_failed','message':str(rollback_error)})
                return
            transaction_path.unlink(missing_ok=True)
        busy = ('Закройте Studio' in str(exc) or 'выключено' in str(exc)
                or isinstance(exc, (RetryDownload, urllib.error.URLError, TimeoutError, ConnectionError)))
        if not busy and ready.exists():
            ready.rename(state_dir/('rejected-'+uuid.uuid4().hex+'.json'))
        _write(state_dir/'last-result.json', {'status':'deferred' if busy else 'rejected','message':str(exc),
                                             'version':payload.get('version') if isinstance(payload, dict) else None,
                                             'sha256':payload.get('archive',{}).get('sha256') if isinstance(payload, dict) else None})
        subprocess.Popen([str(root/'MiniMax Studio.exe'), '--skip-auto-update', *original_args],
                         cwd=root, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    finally:
        if display:
            try: (display/'done').touch()
            except OSError: pass
        if progress_window: progress_window.close()
        if mutex:
            kernel.ReleaseMutex.argtypes = [wintypes.HANDLE]
            kernel.ReleaseMutex(mutex)
            kernel.CloseHandle(mutex)


if __name__ == '__main__':
    apply(Path(sys.argv[1]), int(sys.argv[2]), sys.argv[3], sys.argv[4:])
