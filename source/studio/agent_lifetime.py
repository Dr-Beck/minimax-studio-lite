"""Explicit local agent host: no desktop, logon task, browser or auto-resume."""
from contextlib import contextmanager
import base64
import json
import os
from pathlib import Path
import subprocess
import time

from .storage import StudioError


@contextmanager
def host_lock(root, name, timeout=60):
    path = Path(root) / 'runtime' / name
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a+b') as handle:
        handle.seek(0, 2)
        if handle.tell() == 0:
            handle.write(b'0')
            handle.flush()
        try:
            handle.seek(0)
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError:
            raise StudioError('Хранилищем уже владеет работающий backend. Клиент подключится к нему.',409) from None
        try:
            yield
        finally:
            handle.seek(0)
            if os.name == 'nt':
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle, fcntl.LOCK_UN)


@contextmanager
def start_lock(root, timeout=60):
    """Serialize the complete check/start/readiness sequence across clients."""
    deadline = time.monotonic() + timeout
    while True:
        guard = host_lock(root, 'agent-start.lock')
        try:
            guard.__enter__()
            break
        except StudioError as exc:
            if exc.status != 409 or time.monotonic() >= deadline:
                raise
            time.sleep(.1)
    try:
        yield
    finally:
        guard.__exit__(None, None, None)


def _windows_process_identity(pid):
    """Return process executable and Windows creation FILETIME, or None if inaccessible."""
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    kernel.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    handle = kernel.OpenProcess(0x1000, False, pid)  # QUERY_LIMITED_INFORMATION
    if not handle:
        return None
    try:
        created, exited, kernel_time, user_time = (wintypes.FILETIME() for _ in range(4))
        size = wintypes.DWORD(32768)
        image = ctypes.create_unicode_buffer(size.value)
        if not kernel.GetProcessTimes(handle, ctypes.byref(created), ctypes.byref(exited), ctypes.byref(kernel_time), ctypes.byref(user_time)):
            return None
        if not kernel.QueryFullProcessImageNameW(handle, 0, image, ctypes.byref(size)):
            return None
        return image.value, (created.dwHighDateTime << 32) | created.dwLowDateTime
    finally:
        kernel.CloseHandle(handle)


def connection_owner_alive(root, row):
    """Reject a reused PID using its executable and creation time, never stop it."""
    from .data_cleanup import process_alive
    pid = row.get('pid')
    if type(pid) is not int or pid <= 0 or not process_alive(pid):
        return False
    if os.name != 'nt':
        return True
    identity = _windows_process_identity(pid)
    if identity is None:
        return True  # Access denied cannot prove that a live host is absent.
    executable, created = identity
    folder = Path(root).resolve() / 'runtime' / 'python'
    expected = {os.path.normcase(str(folder / name)) for name in ('python.exe', 'pythonw.exe')}
    if os.path.normcase(executable) not in expected:
        return False
    try:
        written = (Path(root) / 'runtime' / 'agent-connection.json').stat().st_mtime_ns // 100 + 116444736000000000
    except OSError:
        return True  # An owner may be publishing a replacement receipt.
    return created <= written


def agent_host_locked(root):
    """Detect the existing agent owner even if its receipt is stale or missing."""
    try:
        with host_lock(root, 'agent-host.lock'):
            return False
    except StudioError as exc:
        if exc.status != 409:
            raise
        return True


def spawn_host(root):
    root = Path(root).resolve()
    python = root / 'runtime/python/python.exe'
    if not python.is_file() or not (root / 'app.py').is_file():
        raise StudioError('Portable Python или app.py не найден.', 404)
    command = [str(python), '-B', str(root / 'app.py'), '--agent', '--port', '0']
    if os.name == 'nt':
        # WMI is the process broker: the host survives the caller's SSH/exec Job
        # Object. No password, permanent task, interactive token or admin change.
        def literal(value):
            return "'" + value.replace("'", "''") + "'"
        script = ("$ErrorActionPreference='Stop'; "
                  "$startup=New-CimInstance -ClassName Win32_ProcessStartup -ClientOnly -Property @{ShowWindow=[uint16]0}; "
                  "$r=Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{"
                  "CommandLine=" + literal(subprocess.list2cmdline(command)) + ";CurrentDirectory=" + literal(str(root)) + ";ProcessStartupInformation=$startup}; "
                  "if($r.ReturnValue -ne 0){throw ('Studio process creation failed: '+$r.ReturnValue)}; "
                  "@{pid=[int]$r.ProcessId}|ConvertTo-Json -Compress")
        encoded = base64.b64encode(script.encode('utf-16-le')).decode('ascii')
        result = subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-EncodedCommand', encoded],
                                capture_output=True, timeout=30, creationflags=subprocess.CREATE_NO_WINDOW)
        if result.returncode:
            raise StudioError('Не удалось запустить фоновую Studio через Windows WMI. ' + result.stderr.decode('utf-8', errors='replace')[-1000:], 503)
        return int(json.loads(result.stdout)['pid'])
    return subprocess.Popen(command, cwd=root, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, start_new_session=True).pid


@contextmanager
def process_exit_waiter(pid):
    """Capture a Windows process handle before shutdown, immune to PID reuse."""
    if os.name == 'nt':
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = kernel.OpenProcess(0x100000, False, pid)
        if not handle:
            raise StudioError('Не удалось подтвердить процесс Studio перед остановкой.', 409)
        try:
            yield lambda seconds: kernel.WaitForSingleObject(handle, int(seconds * 1000)) == 0
        finally:
            kernel.CloseHandle(handle)
    else:
        def wait(seconds):
            deadline = time.monotonic() + seconds
            while time.monotonic() < deadline:
                try:
                    os.kill(pid, 0)
                except ProcessLookupError:
                    return True
                time.sleep(0.1)
            return False
        yield wait
