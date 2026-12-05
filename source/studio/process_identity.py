"""Conservative renderer identity, including PID reuse, for recovery."""
import os

def _inspect(pid):
    if os.name!='nt' or type(pid) is not int or pid<=0:return ('unknown',None)
    import ctypes
    from ctypes import wintypes
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.OpenProcess.argtypes=[wintypes.DWORD,wintypes.BOOL,wintypes.DWORD]
    kernel.OpenProcess.restype=wintypes.HANDLE
    kernel.GetProcessTimes.argtypes=[wintypes.HANDLE,*([ctypes.POINTER(wintypes.FILETIME)]*4)]
    kernel.GetProcessTimes.restype=wintypes.BOOL
    kernel.WaitForSingleObject.argtypes=[wintypes.HANDLE,wintypes.DWORD]
    kernel.WaitForSingleObject.restype=wintypes.DWORD
    kernel.CloseHandle.argtypes=[wintypes.HANDLE]
    handle=kernel.OpenProcess(0x101000,False,pid)
    if not handle:
        return ('dead',None) if ctypes.get_last_error()==87 else ('unknown',None)
    try:
        creation,exit_time,kernel_time,user_time=(wintypes.FILETIME() for _ in range(4))
        if not kernel.GetProcessTimes(handle,ctypes.byref(creation),ctypes.byref(exit_time),
                                      ctypes.byref(kernel_time),ctypes.byref(user_time)):
            return ('unknown',None)
        start=(creation.dwHighDateTime<<32)|creation.dwLowDateTime
        wait=kernel.WaitForSingleObject(handle,0)
        if wait==0:return ('dead',start)
        if wait==258:return ('alive',start)
        return ('unknown',None)
    finally:kernel.CloseHandle(handle)

def capture(pid,instance_id):
    if not isinstance(instance_id,str) or not instance_id:return None
    state,start=_inspect(pid)
    if state!='alive' or not isinstance(start,int) or start<=0:return None
    return {'pid':pid,'start_time':start,'instance_id':instance_id}

def state(proof):
    if (not isinstance(proof,dict) or type(proof.get('pid')) is not int or
            type(proof.get('start_time')) is not int or proof['start_time']<=0 or
            not isinstance(proof.get('instance_id'),str) or not proof['instance_id']):
        return 'unknown'
    status,start=_inspect(proof['pid'])
    if status=='dead':return 'dead'
    if status!='alive' or not isinstance(start,int):return 'unknown'
    return 'alive' if start==proof['start_time'] else 'dead'
