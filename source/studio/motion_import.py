import copy
import json
import math
import shutil
import subprocess
import threading
from pathlib import Path

from .storage import StudioError, atomic_json, identifier, uid
from . import motion_workspace as ws
from .motion_free_workspace import _render_config, _events



def _automatic_take(takes):
    if len(takes) <= 1:
        return takes[0].get('name') if takes and isinstance(takes[0], dict) else None
    eligible = []
    for row in takes:
        if not isinstance(row, dict) or not isinstance(row.get('name'), str): return None
        duration = row.get('duration')
        if type(duration) not in (int, float) or not math.isfinite(duration): return None
        if duration > 0: eligible.append(row['name'])
    return eligible[0] if len(eligible) == 1 else None

def start(service, pid, data, stream, length):
    root = _render_config(service)
    name = str(data.get('filename', '')).replace('\\', '/').rsplit('/', 1)[-1]
    suffix = Path(name).suffix.lower()
    if suffix not in ('.npz', '.bvh', '.fbx'):
        raise StudioError('Выберите файл NPZ, BVH или FBX.')
    if not length:
        raise StudioError('Файл пуст.')
    take = data.get('take')
    if take is not None and (not isinstance(take, str) or not take or len(take) > 500):
        raise StudioError('Некорректное имя дубля.')
    start_at = data.get('start')
    end_at = data.get('end')
    for value in (start_at, end_at):
        if value is not None and (type(value) not in (int, float) or not math.isfinite(value) or value < 0):
            raise StudioError('Некорректное время фрагмента.')
    if end_at is not None and end_at <= (start_at or 0):
        raise StudioError('Конец фрагмента должен быть позже начала.')
    index = data.get('scene_index', 0)
    with service.store.lock:
        project, target = ws._checked(service.store, pid, data)
        scene_id = identifier(target['id'])
        key = (pid, scene_id)
        existing = ws._scene_running(service).get(key)
        if existing:
            if target.get('motion', {}).get('generation', {}).get('operation') == 'import':
                return ws.view(service, pid, index)
            raise StudioError('Сцена движения уже обрабатывается.', 409)
        if not hasattr(service, '_motion_shutdown'):
            service._motion_shutdown = threading.Event()
            service._motion_threads = set()
        if service._motion_shutdown.is_set():
            raise StudioError('Studio завершает работу.', 409)
        token = uid()
        folder = service.store.project_dir(pid) / 'motion' / scene_id / token
        folder.mkdir(parents=True, exist_ok=False)
        original = folder / ('source' + suffix)
        state = target.setdefault('motion', {})
        snapshot_keys = ('scene', 'render', 'previous_render', 'motion_path', 'motion_segments', 'motion_quality', 'import', 'generation')
        old_motion = {k:copy.deepcopy(state[k]) for k in snapshot_keys if k in state}
        if state.get('generation', {}).get('status') == 'needs_selection':
            prior = state['generation'].get('previous_generation')
            if prior is None: old_motion.pop('generation', None)
            else: old_motion['generation'] = copy.deepcopy(prior)
        old_scene = copy.deepcopy(ws._current(state))
        scene = copy.deepcopy(old_scene if ws._mode(old_scene) == 'free' else ws.FREE_DEFAULT)
        ratio = project.get('aspect_ratio', '16:9')
        from .resolution import project_dimensions
        size = project_dimensions(project)
        event = threading.Event()
        _events(service)[token] = event
        ws._running(service).add(token)
        ws._scene_running(service)[key] = token
        state['generation'] = {'status': 'running', 'phase': 'uploading', 'operation': 'import', 'token': token}
        service.store.save(project, 'motion_import_start')

    try:
        # The transfer may be large or slow. Do not hold the project lock while
        # receiving it; reserve the scene first and preserve its old content.
        if shutil.disk_usage(folder).free < length + 16 * 1024 * 1024:
            raise StudioError('Недостаточно места для копии исходного файла.', 507)
        with original.open('xb') as out:
            left = length
            while left:
                if event.is_set() or service._motion_shutdown.is_set(): raise InterruptedError('Импорт отменён.')
                chunk = stream.read(min(left, 1024 * 1024))
                if not chunk: raise StudioError('Загрузка файла прервалась.')
                out.write(chunk)
                left -= len(chunk)
        with service.store.lock:
            current = service.store.get(pid)
            selected = next((x for x in current['scenes'] if x.get('id') == scene_id), None)
            if selected and selected.get('motion', {}).get('generation', {}).get('token') == token:
                selected['motion']['generation']['phase'] = 'converting'
                service.store.save(current, 'motion_import_received')
    except Exception as exc:
        with service.store.lock:
            try:
                current = service.store.get(pid)
                selected = next((x for x in current['scenes'] if x.get('id') == scene_id), None)
                if selected and selected.get('motion', {}).get('generation', {}).get('token') == token:
                    selected['motion']['generation'].update(status='cancelled' if event.is_set() else 'failed', error=str(exc)[:2000])
                    service.store.save(current, 'motion_import_receive_failed')
            finally:
                ws._running(service).discard(token)
                if ws._scene_running(service).get(key) == token: del ws._scene_running(service)[key]
                _events(service).pop(token, None)
        shutil.rmtree(folder, ignore_errors=True)
        raise

    def worker():
        nonlocal take
        cancelled = lambda: event.is_set() or service._motion_shutdown.is_set() or (getattr(service, 'closing', None) and service.closing.is_set())
        result = None
        retained = False
        try:
            converter = Path(__file__).parent / 'motion' / 'mocap_convert.py'
            converted = folder / 'motion_00.npz'
            metadata_path = folder / 'import.json'
            command = [str(root / 'env' / 'Scripts' / 'python.exe'), '-B', str(converter), str(original), '--output', str(converted), '--metadata', str(metadata_path)]
            if suffix == '.fbx' and not take:
                listing_cmd = [str(root / 'env' / 'Scripts' / 'python.exe'), '-B', str(converter), str(original), '--list-takes']
                with (folder / 'listing.log').open('w+b') as listing, (folder / 'listing-error.log').open('w+b') as listing_error:
                    process = subprocess.Popen(listing_cmd, cwd=root, stdout=listing, stderr=listing_error, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
                    try:
                        while True:
                            try:
                                code = process.wait(timeout=.25)
                                break
                            except subprocess.TimeoutExpired:
                                if cancelled(): raise InterruptedError('Импорт отменён.')
                        listing.seek(0)
                        listing_text = listing.read(1024 * 1024).decode('utf-8', errors='replace')
                        if code:
                            listing_error.seek(0)
                            raise StudioError('Не удалось прочитать список дублей FBX: ' + listing_error.read(4096).decode('utf-8', errors='replace')[-1000:])
                        takes = json.loads(listing_text).get('takes', [])
                    finally:
                        if process.poll() is None:
                            process.terminate()
                            try: process.wait(timeout=5)
                            except subprocess.TimeoutExpired:
                                process.kill(); process.wait()
                (folder / 'listing.log').unlink(missing_ok=True)
                (folder / 'listing-error.log').unlink(missing_ok=True)
                auto_take = _automatic_take(takes)
                if auto_take: take = auto_take
                if len(takes) > 1 and not auto_take:
                    with service.store.lock:
                        current = service.store.get(pid)
                        selected = next((x for x in current['scenes'] if x.get('id') == scene_id), None)
                        if selected and selected.get('motion', {}).get('generation', {}).get('token') == token:
                            selected['motion']['generation'].update(status='needs_selection', phase='select_take', takes=takes, pending_path=str(original.relative_to(service.store.project_dir(pid))), filename=name, previous_generation=old_motion.get('generation'))
                            service.store.save(current, 'motion_import_choose_take')
                            retained = True
                    return
            if take: command += ['--take', take]
            if start_at is not None: command += ['--start', str(start_at)]
            if end_at is not None: command += ['--end', str(end_at)]
            with (folder / 'worker.log').open('w+b') as log:
                process = subprocess.Popen(command, cwd=root, stdout=log, stderr=subprocess.STDOUT, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
                try:
                    while True:
                        try:
                            code = process.wait(timeout=.25)
                            break
                        except subprocess.TimeoutExpired:
                            if cancelled(): raise InterruptedError('Импорт отменён.')
                    if code:
                        log.seek(0, 2); length = log.tell(); log.seek(max(0, length - 4096))
                        message = log.read().decode('utf-8', errors='replace').strip().splitlines()
                        raise StudioError('Не удалось преобразовать файл: ' + (message[-1] if message else 'ошибка конвертера'))
                finally:
                    if process.poll() is None:
                        process.terminate()
                        try: process.wait(timeout=5)
                        except subprocess.TimeoutExpired:
                            process.kill(); process.wait()

            metadata = json.loads(metadata_path.read_text(encoding='utf-8'))
            metadata.update(filename=name, take=take, source_start=start_at or 0, source_end=end_at)
            with service.store.lock:
                project = service.store.get(pid)
                selected = next((s for s in project['scenes'] if s.get('id') == scene_id), None)
                if selected and selected.get('motion', {}).get('generation', {}).get('token') == token:
                    selected['motion']['generation']['phase'] = 'rendering'
                    service.store.save(project, 'motion_import_rendering')
            if cancelled(): raise InterruptedError('Импорт отменён.')
            from .motion.generic_scene import render_motion
            output = render_motion(converted, scene, folder, root / 'env' / 'Scripts' / 'python.exe', kimodo_root=root, preview_size=size, cancelled=cancelled)
            if cancelled(): raise InterruptedError('Импорт отменён.')
            project_dir = service.store.project_dir(pid)
            result = {'status':'completed', 'token':token, 'motion_path':str(converted.relative_to(project_dir)), 'aspect_ratio':ratio, 'frame_size':list(size)}
            for k in ('main', 'side', 'main_still', 'side_still', 'camera_samples', 'pose_samples'):
                if output.get(k):
                    path = Path(output[k]).resolve()
                    if path.parent != folder.resolve(): raise StudioError('Рендерер вернул файл вне задания.')
                    result[k] = str(path.relative_to(project_dir))
            if not result.get('main'): raise StudioError('Рендерер не создал видео предпросмотра.')
            atomic_json(folder / '.studio-motion-owned.json', {'project_id':pid, 'scene_id':scene_id, 'token':token, 'files':[x.name for x in folder.iterdir() if x.is_file()]})
            with service.store.lock:
                project = service.store.get(pid)
                selected = next((s for s in project['scenes'] if s.get('id') == scene_id), None)
                if selected:
                    state = selected.get('motion', {})
                    gen = state.get('generation', {})
                    if gen.get('token') == token:
                        if ws._current(state) != old_scene:
                            gen.update(status='conflict', error='Постановка изменилась во время импорта. Результат сохранён отдельно.')
                            state.setdefault('generation_conflicts', []).append({'token':token, 'motion_path':result['motion_path'], 'scene':scene})
                        else:
                            history = state.setdefault('undo', [])
                            history.append({'_motion_snapshot': old_motion})
                            del history[:-30]
                            if state.get('render', {}).get('status') == 'completed': state['previous_render'] = state['render']
                            state['scene'] = scene
                            state['motion_path'] = result['motion_path']
                            state['motion_segments'] = copy.deepcopy(scene['segments'])
                            state['import'] = {**metadata, 'source_path':str(original.relative_to(project_dir))}
                            state['render'] = result
                            gen.update(status='completed', phase='completed')
                        service.store.save(project, 'motion_imported')
        except Exception as exc:
            with service.store.lock:
                try:
                    project = service.store.get(pid)
                    selected = next((s for s in project['scenes'] if s.get('id') == scene_id), None)
                    if selected and selected.get('motion', {}).get('generation', {}).get('token') == token:
                        selected['motion']['generation'].update(status='cancelled' if cancelled() else 'failed', error=str(exc)[:2000])
                        service.store.save(project, 'motion_import_failed')
                except Exception:
                    pass
        finally:
            with service.store.lock:
                ws._running(service).discard(token)
                if ws._scene_running(service).get(key) == token: del ws._scene_running(service)[key]
                _events(service).pop(token, None)
                service._motion_threads.discard(threading.current_thread())
            if result is None and not retained:
                shutil.rmtree(folder, ignore_errors=True)
    thread = threading.Thread(target=worker, name='studio-motion-import', daemon=True)
    with service.store.lock:
        service._motion_threads.add(thread)
        thread.start()
    return ws.view(service, pid, index)
