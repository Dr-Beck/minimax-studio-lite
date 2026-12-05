"""Owned Windows process group for immediate desktop shutdown."""
import os


class DesktopProcessGroup:
    """Windows kernel kills this backend's descendants even if it crashes.

    The handle is deliberately not inherited by children. Never attach any
    pre-existing browser, ComfyUI or model service to this group.
    """
    def __init__(self):
        self.handle = None
        if os.name != 'nt':
            return
        import ctypes as c
        from ctypes import wintypes as w
        size = c.c_size_t

        class Basic(c.Structure):
            _fields_ = [('process_time', c.c_longlong), ('job_time', c.c_longlong),
                        ('flags', w.DWORD), ('min_ws', size), ('max_ws', size),
                        ('active_limit', w.DWORD), ('affinity', size),
                        ('priority', w.DWORD), ('scheduling', w.DWORD)]

        class IO(c.Structure):
            _fields_ = [(name, c.c_ulonglong) for name in ('read_ops', 'write_ops', 'other_ops', 'read_bytes', 'write_bytes', 'other_bytes')]

        class Extended(c.Structure):
            _fields_ = [('basic', Basic), ('io', IO), ('process_memory', size),
                        ('job_memory', size), ('peak_process_memory', size), ('peak_job_memory', size)]

        kernel = c.WinDLL('kernel32', use_last_error=True)
        kernel.CreateJobObjectW.argtypes = [c.c_void_p, w.LPCWSTR]
        kernel.CreateJobObjectW.restype = w.HANDLE
        kernel.SetInformationJobObject.argtypes = [w.HANDLE, c.c_int, c.c_void_p, w.DWORD]
        kernel.SetInformationJobObject.restype = w.BOOL
        kernel.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
        kernel.AssignProcessToJobObject.restype = w.BOOL
        kernel.GetCurrentProcess.restype = w.HANDLE
        kernel.CloseHandle.argtypes = [w.HANDLE]
        kernel.CloseHandle.restype = w.BOOL
        handle = kernel.CreateJobObjectW(None, None)
        if not handle:
            raise c.WinError(c.get_last_error())
        info = Extended()
        info.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not kernel.SetInformationJobObject(handle, 9, c.byref(info), c.sizeof(info)) or not kernel.AssignProcessToJobObject(handle, kernel.GetCurrentProcess()):
            error = c.get_last_error()
            kernel.CloseHandle(handle)
            raise c.WinError(error)
        self.kernel, self.handle = kernel, handle

    def close(self):
        if self.handle:
            # Force-close the backend and its children; persisted files are atomic.
            self.kernel.CloseHandle(self.handle)

    def watch_owner(self, pid, root):
        if os.name != 'nt' or pid != os.getppid():
            raise ValueError('The desktop owner must be the actual launcher parent')
        import ctypes as c
        from ctypes import wintypes as w
        import threading
        from pathlib import Path
        kernel = self.kernel
        kernel.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
        kernel.OpenProcess.restype = w.HANDLE
        kernel.WaitForSingleObject.argtypes = [w.HANDLE, w.DWORD]
        kernel.WaitForSingleObject.restype = w.DWORD
        owner = kernel.OpenProcess(0x100000, False, pid)
        if not owner:
            raise c.WinError(c.get_last_error())
        def wait_for_owner():
            kernel.WaitForSingleObject(owner, 0xFFFFFFFF)
            try:
                marker = Path(root) / 'runtime/desktop-closed.txt'
                marker.parent.mkdir(parents=True, exist_ok=True)
                marker.write_text(str(os.getpid()), encoding='ascii')
            finally:
                self.close()
        threading.Thread(target=wait_for_owner, daemon=True, name='studio-desktop-owner').start()
