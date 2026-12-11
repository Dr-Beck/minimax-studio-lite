"""Explicit erasure of Studio-owned creative data after owned processes stop."""
import os
import shutil
import stat
import time
from pathlib import Path

from .storage import StudioError, atomic_json, read_json

MARKER = 'runtime/data-cleanup-request.json'
RUNTIME_DATA = ('logs', 'raw-recovery', 'writer', 'writer-images', 'tmp', 'browser-cache', 'face_refine_cache',
                'browser-profile', 'chrome-profile', 'tests', 'cache', 'cuda', 'triton',
                'inductor', 'torch', 'huggingface', 'pip', 'pycache',
                'generation-browser-qa', 'generation-playback-qa',
                'headless-media-chrome-qa', 'headless-qa', 'headless-ux-audit',
                'portable', 'portable-check', 'model-downloads', 'lora-downloads')
AUTH_FILES = {'auth.json', 'config.toml'}


def roots(root):
    from .h3_terms import acceptance_path
    root = Path(root).resolve()
    # No user-supplied paths. Preserve connections, keys and installed runtimes.
    paths = [root / 'Output', root / 'Проекты', root / 'Референсы']
    data = root / 'data'
    if data.exists():
        paths += [p for p in data.iterdir() if p.name not in ('settings.json', 'private', 'projects', 'lora-library.json')]
        # Even the preview excludes legacy characters awaiting migration.
        paths += [p for p in (data/'projects').iterdir()
                  if not p.is_dir() or read_json(p/'project.json',{}).get('workspace')!='refmod'] if (data/'projects').is_dir() else []
    private = data / 'private'
    if private.exists():
        protected = {'credentials.json', 'motion-local.json', acceptance_path(root).name}
        paths += [p for p in private.iterdir() if os.path.normcase(p.name) not in {os.path.normcase(name) for name in protected}]
    paths += [root / 'engine' / name for name in ('input', 'output', 'temp', 'user')]
    paths += [root / 'runtime' / name for name in RUNTIME_DATA]
    runtime = root / 'runtime'
    if runtime.exists():
        paths += [p for p in runtime.iterdir() if p.name.startswith(('fresh-qa-', 'tmp')) and p not in paths]
        paths += [p for p in runtime.iterdir() if p.is_file() and (p.suffix == '.log' or p.name in ('engine-process.json', 'desktop-closed.txt'))]
    home = runtime / 'codex-home'
    if home.exists():
        paths += [p for p in home.iterdir() if p.name not in AUTH_FILES]
    qa = runtime / 'qa'
    if qa.exists():
        # Verification trees also contain uploaded photos, chunks and histories.
        # Installed models are in engine/models or runtime/model-backups.
        paths.append(qa)
    return [p for p in paths if p.exists() or p.is_symlink()]


def checked_location(root, path):
    root = Path(root).resolve()
    if path.resolve() == root or not path.resolve().is_relative_to(root):
        raise StudioError('Очистка остановлена: путь выходит за папку Studio.', 409)
    for item in (path, *path.parents):
        if item == root:break
        if item.is_symlink() or item.is_junction():
            raise StudioError('Очистка остановлена: в данных есть ссылка на другую папку.', 409)


def checked_tree(root, path):
    root = Path(root).resolve()
    if path.resolve() == root or not path.resolve().is_relative_to(root):
        raise StudioError('Очистка остановлена: путь выходит за папку Studio.', 409)
    for item in (path, *path.parents):
        if item == root:
            break
        if item.is_symlink() or item.is_junction():
            raise StudioError('Очистка остановлена: в данных есть ссылка на другую папку.', 409)
    entries = [path]
    if path.is_dir():
        def failed(error):
            raise error
        for directory, dirs, files in os.walk(path, followlinks=False, onerror=failed):
            for name in dirs + files:
                item = Path(directory) / name
                if item.is_symlink() or item.is_junction():
                    raise StudioError('Очистка остановлена: в данных есть ссылка на другую папку.', 409)
                entries.append(item)
    return entries


def plan(root):
    paths = roots(root)
    size = count = 0
    for path in paths:
        for item in checked_tree(root, path):
            if item.is_file():
                size += item.stat().st_size
                count += 1
    return {'bytes': size, 'files': count, 'pending': (Path(root) / MARKER).is_file(),
            'folders': [p.relative_to(root).as_posix() for p in paths]}


def _identity(path):
    info=path.stat()
    return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns]


def _engine_queue(engine):
    queue=engine.call('/queue')
    if not isinstance(queue,dict) or not isinstance(queue.get('queue_running'),list) or not isinstance(queue.get('queue_pending'),list):
        raise StudioError('Не удалось подтвердить очередь движка. Очистка не запущена.',409)
    return queue


def schedule(service, payload):
    if payload.get('confirm') is not True:
        raise StudioError('Подтвердите удаление всех сгенерированных данных.')
    if getattr(service, 'desktop_mode', True) is False:
        raise StudioError('Полная очистка запускается через окно MiniMax Studio.exe.', 409)
    with service.store.lock:
        if any(job.get('status') in ('queued','running','cancelling') or
               job.get('status') == 'interrupted' and job.get('submitted')
               for job in service.jobs.values()):
            raise StudioError('Полная очистка затрагивает все проекты. Завершите или остановите задания; старые проекты можно удалить выборочно через корзину.',409)
        engine=getattr(service,'engine',None)
        if engine is not None:
            state=engine.status()
            if state.get('status') == 'ready':
                queue=_engine_queue(engine)
                if queue.get('queue_running') or queue.get('queue_pending'):
                    raise StudioError('В движке есть задания, в том числе прямые /prompt. Дождитесь завершения; старые проекты можно удалить выборочно.',409)
            elif state.get('status') not in ('offline','error'):
                raise StudioError('Состояние движка не подтверждено. Дождитесь завершения запуска или остановки.',409)
            elif state.get('owned') and state.get('status') == 'error':
                raise StudioError('Состояние движка не подтверждено; полная очистка не запущена.',409)
        # Migrate protected legacy characters before fixing the deletion scope.
        from .character_library import migrate
        migrate(service.store)
        root=service.store.root
        paths=roots(root); files=[]; directories=[]
        for path in paths:
            for item in checked_tree(root,path):
                relative=item.relative_to(root).as_posix()
                if item.is_file():files.append([relative,_identity(item)])
                elif item.is_dir():directories.append(relative)
        (root / 'runtime/data-cleanup-result.json').unlink(missing_ok=True)
        (root / 'runtime/data-cleanup-progress.json').unlink(missing_ok=True)
        atomic_json(root / MARKER, {'confirmed':True,'schema':'snapshot-v1','server_pid':os.getpid(),
                                   'files':files,'directories':directories})
        service.cleanup_pending=True
        try:
            if engine is not None and state.get('status')=='ready':
                queue=_engine_queue(engine)
                if queue.get('queue_running') or queue.get('queue_pending'):
                    raise StudioError('В движке появилось задание во время подготовки очистки. Дождитесь его завершения.',409)
        except Exception:
            (root / MARKER).unlink(missing_ok=True)
            service.cleanup_pending=False
            raise
    return {'status':'stopping','message':'Studio закрывается и удаляет подтверждённые данные. Новые и изменённые файлы сохранятся.'}


def process_alive(pid):
    if not pid or os.name != 'nt':
        return False
    import ctypes
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.OpenProcess.restype = ctypes.c_void_p
    kernel.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    handle = kernel.OpenProcess(0x100000, False, int(pid))
    if not handle:
        return ctypes.get_last_error() == 5  # Access denied is not proof of exit.
    try:
        return kernel.WaitForSingleObject(handle, 0) != 0
    finally:
        kernel.CloseHandle(handle)


def _retry_readonly(root, function, filename, error):
    """Retry a Windows deletion denied only by the read-only attribute."""
    if (os.name != 'nt' or not isinstance(error, PermissionError)
            or function not in (os.unlink, os.rmdir)):
        raise error
    path = Path(filename)
    # Revalidate immediately before changing attributes; never touch link targets.
    checked_tree(root, path)
    mode = path.stat().st_mode
    if mode & stat.S_IWRITE:
        raise error  # A lock/ACL failure must remain visible and pending.
    path.chmod(mode | stat.S_IWRITE)
    function(path)


def run_pending(root):
    root = Path(root).resolve()
    marker = root / MARKER
    request = read_json(marker, {})
    if request.get('confirmed') is not True:
        return None
    progress_path = root / 'runtime/data-cleanup-progress.json'
    def progress(stage, completed=0, total=0):
        atomic_json(progress_path, {'stage': stage, 'completed': completed, 'total': total})
    progress('Проверка путей')
    engine = read_json(root / 'runtime/engine-process.json', {})
    if process_alive(request.get('server_pid')) or process_alive(engine.get('pid')):
        raise StudioError('Очистка не началась: прежняя Studio или её движок ещё работает. Закройте их и повторите запуск.', 409)
    if request.get('schema') != 'snapshot-v1' or not isinstance(request.get('files'),list) or not isinstance(request.get('directories'),list):
        # Old markers selected whole future trees and cannot safely be replayed.
        atomic_json(root / 'runtime/data-cleanup-result.json', {'completed':False,'cancelled':True,
            'message':'Старая заявка без снимка отменена: данные сохранены. При необходимости подтвердите очистку заново.'})
        marker.unlink(missing_ok=True)
        return {'completed':False,'cancelled':True}
    files=request['files'];directories=request['directories']; entries=[]
    from .h3_terms import acceptance_path
    protected_settings = {os.path.normcase(os.path.abspath(p)) for p in
                          (root / 'data/private/motion-local.json', acceptance_path(root))}
    skipped_saved_settings = 0
    for row in files:
        if not isinstance(row,list) or len(row)!=2 or not isinstance(row[0],str) or not isinstance(row[1],list):
            raise StudioError('Некорректный снимок очистки; данные сохранены.',409)
        path=root / row[0]
        # A snapshot created by an older Studio may still include this setting.
        if os.path.normcase(os.path.abspath(path)) in protected_settings:
            skipped_saved_settings += 1
            continue
        checked_tree(root,path)
        entries.append((path,row[1]))
    dirs=[]
    for value in directories:
        if not isinstance(value,str):raise StudioError('Некорректный снимок очистки.',409)
        path=root/value; checked_location(root,path);dirs.append(path)
    # Never orphan a project if any of its files appeared or changed after
    # confirmation: preserve the whole project, including project.json.
    projects={path.parent for path,_ in entries if path.name=='project.json'}
    grouped={folder:{} for folder in projects}
    for path,identity in entries:
        for folder in path.parents:
            if folder in grouped:
                grouped[folder][path]=identity
                break
    protected=[]
    for folder,expected in grouped.items():
        current=[p for p in checked_tree(root,folder) if p.is_file()]
        if set(current)!=set(expected) or any(_identity(p)!=expected[p] for p in current):
            protected.append(folder)
    progress('Удаление',0,len(entries))
    skipped=skipped_saved_settings
    for index,(path,identity) in enumerate(entries):
        if any(path.is_relative_to(folder) for folder in protected):
            skipped+=1;continue
        if not path.exists():continue
        checked_tree(root,path)
        if not path.is_file() or _identity(path)!=identity:
            skipped+=1;continue
        deadline=time.monotonic()+5
        while path.exists():
            try:
                try:path.unlink()
                except PermissionError as error:_retry_readonly(root,os.unlink,path,error)
            except PermissionError:
                if time.monotonic()>=deadline:raise
                time.sleep(.1)
        if (index+1)%100==0 and index+1 < len(entries):progress('Удаление',index+1,len(entries))
    for path in sorted(dirs,key=lambda p:len(p.parts),reverse=True):
        if not path.is_dir():continue
        checked_location(root,path)
        try:path.rmdir()
        except OSError as error:
            # New or changed files keep their parent directory.
            if not any(path.iterdir()):
                _retry_readonly(root,os.rmdir,path,error)
    atomic_json(root / 'runtime/data-cleanup-result.json', {'completed': True,'skipped_changed':skipped})
    marker.unlink()
    (root / 'runtime/data-cleanup-now.json').unlink(missing_ok=True)
    progress('Готово', len(entries), len(entries))
    return {'completed': True,'skipped_changed':skipped}
