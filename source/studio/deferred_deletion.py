"""Persist an explicit deletion request without removing files during opaque work."""
from pathlib import Path
import errno
import ipaddress
import os
import socket
from urllib.parse import urlsplit
from .data_cleanup import checked_tree, _identity
from .storage import StudioError, atomic_json, identifier, read_json


class DeletionBusy(Exception):
    pass


def _pid_may_be_alive(pid):
    if os.name != 'nt':
        try:os.kill(pid,0);return True
        except ProcessLookupError:return False
        except OSError:return True
    import ctypes
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.OpenProcess.restype=ctypes.c_void_p
    kernel.WaitForSingleObject.argtypes=[ctypes.c_void_p,ctypes.c_ulong]
    kernel.CloseHandle.argtypes=[ctypes.c_void_p]
    handle=kernel.OpenProcess(0x100000,False,pid)
    if not handle:
        # Invalid PID is conclusive; access denied and all other errors are not.
        return ctypes.get_last_error()!=87
    try:return kernel.WaitForSingleObject(handle,0)!=0
    finally:kernel.CloseHandle(handle)


def _local_listener_refused(url, timeout):
    """Every resolved loopback address must explicitly refuse the connection."""
    try:
        endpoint=urlsplit(url)
        host=endpoint.hostname
        if endpoint.scheme not in ('http','https') or not host:
            return False
        if host.lower() != 'localhost' and not ipaddress.ip_address(host).is_loopback:
            return False
        port=endpoint.port or (443 if endpoint.scheme=='https' else 80)
        addresses=socket.getaddrinfo(host,port,type=socket.SOCK_STREAM)
        if not addresses:return False
        for family,kind,proto,_,address in addresses:
            if not ipaddress.ip_address(address[0]).is_loopback:return False
            with socket.socket(family,kind,proto) as sock:
                sock.settimeout(timeout)
                if sock.connect_ex(address) not in (errno.ECONNREFUSED,10061):return False
        return True
    except (OSError,ValueError,TypeError):
        return False


def _refused_local_listener(url):
    return _local_listener_refused(url, 1)


def _windows_timeout_refused(url):
    # Windows can report WSAEWOULDBLOCK at one second even on a closed local
    # port. A timeout is not proof; wait for a separate explicit refusal.
    return os.name == 'nt' and _local_listener_refused(url, 4)


def _confirmed_stopped(service,engine,state):
    # A timeout, malformed state, live/unknown process or occupied endpoint is
    # never evidence of a stopped renderer. PID reuse conservatively defers.
    if state.get('status') != 'offline':return False
    status=state.get('transport_error_status')
    if status not in (502,504):return False
    process=getattr(engine,'process',None)
    known_dead=False
    try:
        if process is not None:
            if process.poll() is None:return False
            known_dead=True
    except (OSError,TypeError):return False
    record=service.store.root/'runtime'/'engine-process.json'
    if record.exists():
        try:data=read_json(record,None)
        except (OSError,ValueError,TypeError):return False
        if not isinstance(data,dict) or type(data.get('pid')) is not int or not 0 < data['pid'] <= 0xffffffff:return False
        if _pid_may_be_alive(data['pid']):return False
        known_dead=True
    if not known_dead:return False
    if status == 504:return _windows_timeout_refused(state.get('url'))
    return _refused_local_listener(state.get('url'))


def location(root, pid):
    return Path(root) / 'runtime' / 'deferred-deletions' / (identifier(pid) + '.json')


def snapshot(root, folder):
    return {p.relative_to(folder).as_posix(): _identity(p)
            for p in checked_tree(root, folder) if p.is_file()}


def busy(service, pid):
    # A Studio job can be preparing a graph before it reaches Comfy's queue.
    if any(j.get('status') in ('queued', 'running', 'cancelling') for j in service.jobs.values()):
        return True
    engine = getattr(service, 'engine', None)
    if engine is None:
        return False
    try:state = engine.status(fresh=True)
    except (StudioError,OSError,ValueError,TypeError):return True
    if not isinstance(state,dict):return True
    if state.get('status') == 'offline':
        return not _confirmed_stopped(service,engine,state)
    if state.get('status') not in ('ready', 'configuration_changed'):
        return True
    queue = engine.call('/queue', timeout=3)
    if not isinstance(queue, dict) or not isinstance(queue.get('queue_running'), list) or not isinstance(queue.get('queue_pending'), list):
        raise StudioError('Не удалось проверить очередь движка. Данные сохранены.', 409)
    if not (queue['queue_running'] or queue['queue_pending']):return False
    try:
        proof=engine.call('/studio/deletion-check', {'project_id':pid}, timeout=3)
        return not (isinstance(proof,dict) and proof.get('independent') is True)
    except (StudioError, OSError, ValueError, TypeError):
        return True


def schedule(service, project, folder):
    path = location(service.store.root, project['id'])
    # Preserve the original confirmation snapshot across repeated attempts.
    if not path.exists():
        atomic_json(path, {'id': project['id'], 'revision': project['revision'],
                           'title': project['title'], 'folder': str(folder.resolve()),
                           'files': snapshot(service.store.root, folder), 'status': 'pending'})
    return {'deleted': False, 'deferred': True}


def listing(service):
    directory = location(service.store.root, 'placeholder').parent
    result=[]
    for path in directory.glob('*.json'):
        row=read_json(path,{})
        if not isinstance(row,dict) or row.get('id')!=path.stem:continue
        try:
            folder=service.store.project_dir(row['id'])
            changed=(str(folder.resolve())!=row.get('folder') or snapshot(service.store.root,folder)!=row.get('files'))
        except (OSError, ValueError, StudioError):changed=True
        result.append({'id':row['id'],'title':row.get('title'),'status':'pending','changed':changed,
                       'message':('Проект изменился после запроса. Проверьте новые файлы перед повторным подтверждением.' if changed else
                                  'Файлы сохранены. После завершения работы проверьте проект и подтвердите удаление повторно. Если состояние двигателя неизвестно, штатно запустите и остановите его перед повторной попыткой.')})
    return result


def cancel(service, pid):
    with service.store.lock:
        path = location(service.store.root, pid)
        if not path.exists():
            raise StudioError('Отложенное удаление не найдено.', 404)
        path.unlink()
        return {'cancelled': True}
