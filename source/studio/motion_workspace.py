import copy
import json
import re
import threading
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

from .storage import StudioError, identifier, revision_error

DEFAULT = {'event_time': 5.5, 'orbit_side': 'left', 'camera_points': [],
           'pose': {'palm_roll_degrees': 0, 'gaze_strength': 0.94, 'contact_offset': 0}, 'custom': {}}
FREE_DEFAULT = {'mode': 'free', 'segments': [], 'source_text': '', 'camera_points': [],
                'prop': {'type': 'none', 'anchor': 'auto', 'position': [0, 0, 0], 'yaw_degrees': 0, 'seat_height': 0.45}, 'pose_edits': []}


def _current(motion):
    return motion.get('scene', FREE_DEFAULT)


def _mode(scene):
    return scene.get('mode', 'phone')


def _scene(project, index):
    if type(index) is not int or not 0 <= index < len(project['scenes']):
        raise StudioError('Укажите существующую сцену.')
    return project['scenes'][index]


def _checked(store, pid, data):
    project = store.get(pid)
    if type(data.get('revision')) is not int or data['revision'] != project['revision']:
        raise revision_error(project, data.get('revision'))
    index = data.get('scene_index', 0)
    scene = _scene(project, index)
    if 'scene_id' in data and data['scene_id'] != scene.get('id'):
        raise StudioError('Выбранная часть изменилась. Откройте её снова; движение сохранено.', 409, code='motion_target_changed')
    if 'take_id' in data and data['take_id'] is not None and not any(t.get('id') == data['take_id'] for t in scene.get('takes', [])):
        raise StudioError('Выбранный вариант этой части не найден.', 409, code='motion_target_changed')
    if 'parent_take_id' in data and data['parent_take_id'] != _parent(project, index, data.get('take_id')):
        raise StudioError('Родительский дубль изменился. Обновите привязку движения.', 409, code='motion_parent_changed')
    return project, scene


def _parent(project, index, take_id=None):
    if not index:
        return None
    scene = _scene(project, index)
    selected = next((t for t in scene.get('takes', []) if take_id and t.get('id') == take_id), None)
    config = (selected or {}).get('config') or {}
    if config.get('boundary_parent_take_id'):
        return config['boundary_parent_take_id']
    if 'previous_take_id' in config:
        return config['previous_take_id']
    return project['scenes'][index - 1].get('accepted_take_id')


def _target(project, index, take_id=None):
    scene = _scene(project, index)
    return {'scene_id': scene.get('id'), 'scene_index': index,
            'take_id': take_id, 'parent_take_id': _parent(project, index, take_id)}


def _preview_binding(project, index, data):
    if not any(k in data for k in ('scene_id', 'take_id', 'parent_take_id')):
        return None
    return _target(project, index, data.get('take_id'))


def _boundary(service, project, index, take_id=None):
    """Expose the actual parent video and, separately, its recorded motion guide."""
    from .storage import contained, read_json
    parent = _parent(project, index, take_id)
    boundary = {'parent_take_id': parent, 'video_url': None, 'camera_point': None, 'pose': None}
    if not parent:
        return boundary
    previous = project['scenes'][index - 1]
    takes = previous.get('takes', [])
    take = next((t for t in takes
                 if t.get('id') == parent and t.get('status') == 'completed'), None)
    if not take:
        return boundary
    boundary['parent_number'] = takes.index(take) + 1
    boundary['accepted_number'] = next((i for i, t in enumerate(takes, 1)
                                        if t.get('id') == previous.get('accepted_take_id')), None)
    try:
        parent = identifier(parent)
        root = service.store.project_dir(project['id'])
        folder = contained(root, 'takes/' + parent)
        # Match the video presented by Studio, including the composite when available.
        name = 'composite.mp4' if take.get('composite') else 'video.mp4'
        if (folder / name).is_file():
            boundary['video_url'] = f'/media/{project["id"]}/takes/{parent}/{name}'
        request = read_json(folder / 'request.json', {})
        render = (((request.get('scene') or {}).get('motion') or {}).get('render') or {})
        if render.get('status') != 'completed':
            return boundary
        def samples(key):
            path = render.get(key)
            return read_json(contained(root, path), {}) if isinstance(path, str) else {}
        camera = samples('camera_samples')
        frames = camera.get('frames', []) if isinstance(camera, dict) else camera
        last = frames[-1] if isinstance(frames, list) and frames else None
        point = last.get('main', last) if isinstance(last, dict) else None
        if isinstance(point, dict) and 'eye' in point and 'target' in point:
            boundary['camera_point'] = {'time': 0, 'eye': point['eye'], 'target': point['target']}
        pose = samples('pose_samples')
        if isinstance(pose, dict) and isinstance(pose.get('joints'), list) and pose['joints']:
            boundary['pose'] = {'names': pose.get('names', []), 'joints': pose['joints'][-1]}
        if boundary['camera_point'] or boundary['pose']:
            boundary['guide_source'] = 'parent_motion_preview_not_verified_against_video'
    except (StudioError, OSError, ValueError, TypeError, KeyError):
        pass
    return boundary


def _boundary_motion_path(service, project, index, take_id=None):
    """Resolve only the unedited SOMA motion recorded in the accepted take."""
    from .storage import contained, read_json
    parent = _parent(project, index, take_id)
    if not parent:
        return None
    try:
        parent = identifier(parent)
        previous = project['scenes'][index - 1]
        if not any(t.get('id') == parent and t.get('status') == 'completed' for t in previous.get('takes', [])):
            return None
        root = service.store.project_dir(project['id'])
        request = read_json(contained(root, 'takes/' + parent + '/request.json'), {})
        motion = (request.get('scene') or {}).get('motion') or {}
        if (motion.get('scene') or {}).get('pose_edits'):
            return None
        path = motion.get('motion_path')
        if not isinstance(path, str) or not path.lower().endswith('.npz'):
            return None
        resolved = contained(root, path)
        return resolved if resolved.is_file() and not resolved.is_symlink() else None
    except (StudioError, OSError, TypeError, ValueError):
        return None


def _merge(base, patch):
    result = copy.deepcopy(base)
    for key, value in patch.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def _validate(value):
    if isinstance(value, dict) and value.get('mode') == 'free':
        if set(value) - {'mode', 'segments', 'source_text', 'camera_points', 'camera_follow', 'prop', 'pose_edits'}:
            raise StudioError('Некорректные поля свободной сцены движения.')
        if not isinstance(value.get('source_text', ''), str) or len(value.get('source_text', '')) > 60000:
            raise StudioError('Некорректный исходный текст движения.')
        segments = value.get('segments')
        if not isinstance(segments, list):
            raise StudioError('Для движения задайте текст и длительность каждого сегмента.')
        try:
            if segments:
                from .motion.from_text import validate_segments
                validate_segments(segments)
            json.dumps(value, allow_nan=False, ensure_ascii=False)
            from .motion.generic_scene import validate_scene
            validate_scene(value)
        except (TypeError, ValueError, KeyError) as exc:
            raise StudioError(str(exc)) from exc
        return copy.deepcopy(value)
    if not isinstance(value, dict) or set(value) - {'event_time', 'orbit_side', 'camera_points', 'pose', 'custom'}:
        raise StudioError('Некорректные поля сцены движения.')
    if not isinstance(value.get('pose'), dict) or set(value['pose']) != {'palm_roll_degrees', 'gaze_strength', 'contact_offset'}:
        raise StudioError('Некорректные параметры позы.')
    if not isinstance(value.get('camera_points'), list) or not isinstance(value.get('custom', {}), dict):
        raise StudioError('Некорректная камера или дополнительные данные.')
    if any(not isinstance(p, dict) or not {'time', 'eye', 'target'} <= set(p) or set(p) - {'time', 'eye', 'target', 'anchor'} for p in value['camera_points']):
        raise StudioError('Некорректная точка камеры.')
    try:
        encoded = json.dumps(value, allow_nan=False, ensure_ascii=False)
    except (TypeError, ValueError) as exc:
        raise StudioError('Некорректные данные сцены движения.') from exc
    if len(encoded) > 200000:
        raise StudioError('Сцена движения слишком велика.')
    from .motion.kimodo_scene import validate_scene
    try:
        validate_scene(value)
    except (ValueError, TypeError, KeyError) as exc:
        raise StudioError(str(exc)) from exc
    return copy.deepcopy(value)


def view(service, pid, index=0, take_id=None):
    with service.store.lock:
        project = service.store.get(pid)
        scene = _scene(project, index)
        motion = scene.get('motion') or {}
        data = copy.deepcopy(_current(motion))
        render = copy.deepcopy(motion.get('render', {}))
        # A worker is local to this process; an interrupted render never masquerades as running.
        if render.get('status') == 'running' and render.get('token') not in _running(service):
            render.update(status='interrupted', error='Рендер прерван при закрытии Studio. Можно запустить снова.')
            _cleanup(service, project, scene)
        from .resolution import project_dimensions
        mismatch = render.get('aspect_ratio', '16:9') != project.get('aspect_ratio', '16:9') or (project.get('motion_exact_aspect') == project.get('aspect_ratio') and (render.get('frame_size') is not None and render.get('frame_size') != list(project_dimensions(project)) or project.get('aspect_ratio') == '19:9' and render.get('frame_size') is None))
        if render.get('status') == 'completed' and mismatch:
            render.update(status='stale', error='Формат кадра изменился. Пересчитайте макет.')
        if render.get('status') == 'completed':
            for key in ('main', 'side', 'main_still', 'side_still'):
                if render.get(key):
                    render[key + '_url'] = f'/api/motion/file?project_id={pid}&scene_index={index}&view={key}'
        if render.get('status') == 'completed' and render.get('camera_samples'):
            render['camera_samples_url'] = f'/api/motion/camera?project_id={pid}&scene_index={index}'
        if render.get('status') == 'completed' and render.get('pose_samples'):
            render['pose_samples_url'] = f'/api/motion/pose?project_id={pid}&scene_index={index}'
        previous = copy.deepcopy(motion.get('previous_render', {}))
        if render.get('status') == 'stale':
            previous = copy.deepcopy(motion.get('render', {}))
            previous['status'] = 'completed'
        previous_version = '' if render.get('status') == 'stale' else '&version=previous'
        if previous.get('status') == 'completed':
            for key in ('main', 'side', 'main_still', 'side_still'):
                if previous.get(key):
                    previous[key + '_url'] = f'/api/motion/file?project_id={pid}&scene_index={index}&view={key}{previous_version}'
        if previous.get('status') == 'completed' and previous.get('camera_samples'):
            previous['camera_samples_url'] = f'/api/motion/camera?project_id={pid}&scene_index={index}{previous_version}'
        if previous.get('status') == 'completed' and previous.get('pose_samples'):
            previous['pose_samples_url'] = f'/api/motion/pose?project_id={pid}&scene_index={index}{previous_version}'
        generation = copy.deepcopy(motion.get('generation', {}))
        if generation.get('status') in ('running', 'cancelling') and generation.get('token') not in _running(service):
            generation.update(status='interrupted', error='Генерация прервана при закрытии Studio.')
        status = copy.deepcopy(motion.get('story_status', {}))
        # Older failed edit attempts predate the explicit operation marker.
        # The edit worker uses this distinct message; unrelated story failures
        # must never recover an obsolete action draft.
        if (motion.get('story_edit_draft') and not status.get('operation') and
                (status.get('status') == 'planning_edit' or
                 status.get('status') == 'failed' and str(status.get('error', '')).startswith('Не удалось подготовить изменения:'))):
            status['operation'] = 'story_edit'
        if status.get('status') in ('planning', 'planning_edit') and status.get('token') not in getattr(service, '_motion_story_tokens', set()):
            status.update(status='interrupted', error='Подготовка прервана; черновик сохранён. Повторите.')
        if status.get('status') == 'generating' and status.get('generation_token') == generation.get('token'):
            status['status'] = {'running':'generating', 'cancelling':'generating', 'completed':'completed', 'failed':'failed', 'cancelled':'failed', 'interrupted':'interrupted', 'conflict':'conflict'}.get(generation.get('status'),'generating')
            if generation.get('error'): status['error']=generation['error']
        boundary = _boundary(service, project, index, take_id)
        observation = motion.get('boundary_observation') or {}
        if observation.get('parent_take_id') == boundary.get('parent_take_id') and boundary.get('parent_take_id'):
            boundary['observation'] = copy.deepcopy(observation)
        result = {'project_id': pid, 'scene_index': index, 'revision': project['revision'], 'target': _target(project, index, take_id), 'boundary': boundary,
                'aspect_ratio': project.get('aspect_ratio', '16:9'), 'frame_size': list(project_dimensions(project)), 'scene': data, 'generation': generation, 'render': render, 'previous_render': previous, 'can_undo': bool(motion.get('undo')),
                'import': copy.deepcopy(motion.get('import')), 'story': copy.deepcopy(motion.get('story')), 'story_draft': copy.deepcopy(motion.get('story_draft')),
                'story_edit_draft': copy.deepcopy(motion.get('story_edit_draft')), 'story_status': status}
        if motion.get('story_film'):
            from .motion.film import view as film_view
            result['story_film']=film_view(service,pid,index)
        return result


def change(service, pid, data, action):
    store = service.store
    with store.lock:
        project, target = _checked(store, pid, data)
        motion = target.setdefault('motion', {})
        current = _current(motion)
        if action == 'undo':
            history = motion.get('undo', [])
            if not history:
                raise StudioError('Нет предыдущей версии движения.', 409)
            value = history.pop()
            if isinstance(value, dict) and '_motion_snapshot' in value:
                snapshot = value['_motion_snapshot']
                for key in ('scene', 'render', 'previous_render', 'motion_path', 'motion_segments', 'motion_quality', 'import', 'generation'):
                    motion.pop(key, None)
                    if key in snapshot: motion[key] = copy.deepcopy(snapshot[key])
                store.save(project, 'motion_import_undo')
                _cleanup(service, project, target)
                return view(service, pid, data.get('scene_index', 0))
        else:
            if action == 'patch' and not isinstance(data.get('patch'), dict):
                raise StudioError('Правка движения должна быть объектом.')
            value = data.get('scene') if action == 'save' else _merge(current, data['patch'])
            # Explicit camera keys are absolute unless their author opts into tracking.
            if action == 'patch' and _mode(value) == 'free' and 'camera_points' in data['patch'] and 'camera_follow' not in data['patch']:
                value['camera_follow'] = False
            value = _validate(value)
            history = motion.setdefault('undo', [])
            history.append(copy.deepcopy(current))
            del history[:-30]
        if _mode(current) != _mode(value):
            variants = motion.setdefault('variants', {})
            variants[_mode(current)] = {key: copy.deepcopy(motion[key]) for key in ('scene', 'render', 'previous_render', 'motion_path', 'motion_segments', 'motion_quality', 'import') if key in motion}
            variants[_mode(current)]['scene'] = copy.deepcopy(current)
            restored = copy.deepcopy(variants.get(_mode(value), {}))
            for key in ('render', 'previous_render', 'motion_path', 'motion_segments', 'motion_quality', 'import'):
                motion.pop(key, None)
                if key in restored:
                    motion[key] = restored[key]
        motion['scene'] = value
        # Old output remains on disk but cannot be applied to a changed scene.
        if motion.get('render', {}).get('status') == 'completed':
            motion['previous_render'] = motion['render']
        motion.pop('render', None)
        store.save(project, 'motion_edit')
        _cleanup(service, project, target)
    return view(service, pid, data.get('scene_index', 0))


def _running(service):
    if not hasattr(service, '_motion_running'):
        service._motion_running = set()
    return service._motion_running


def _scene_running(service):
    if not hasattr(service, '_motion_scene_running'):
        service._motion_scene_running = {}
    return service._motion_scene_running


def _cleanup(service, project, scene):
    """Remove only our recorded obsolete preview files; preserve unknown data."""
    from .storage import read_json
    pid, scene_id = project['id'], identifier(scene['id'])
    base = service.store.project_dir(pid) / 'motion' / scene_id
    motion_root = base.parent
    if (not base.is_dir() or any(p.is_symlink() or getattr(p, 'is_junction', lambda: False)() for p in (base, motion_root))
            or not base.resolve().is_relative_to(service.store.project_dir(pid).resolve())):
        return
    state = scene.get('motion', {})
    keep = {r.get('token') for r in (state.get('render', {}), state.get('previous_render', {})) if isinstance(r, dict) and r.get('status') == 'completed'}
    for variant in (state, *state.get('variants', {}).values()):
        if not isinstance(variant, dict): continue
        for entry in (variant.get('render', {}), variant.get('previous_render', {}), variant.get('generation', {})):
            if isinstance(entry, dict) and entry.get('status') in ('completed', 'conflict'):
                keep.add(entry.get('token'))
                referenced = entry.get('motion_path')
                if isinstance(referenced, str): keep.add(Path(referenced).parent.name)
        path = variant.get('motion_path')
        if isinstance(path, str):
            keep.add(Path(path).parent.name)
    for undo in state.get('undo', []):
        snapshot = undo.get('_motion_snapshot', {}) if isinstance(undo, dict) else {}
        for entry in (snapshot.get('render', {}), snapshot.get('previous_render', {}), snapshot.get('generation', {})):
            if isinstance(entry, dict):
                keep.add(entry.get('token'))
                if isinstance(entry.get('motion_path'), str): keep.add(Path(entry['motion_path']).parent.name)
        if isinstance(snapshot.get('motion_path'), str): keep.add(Path(snapshot['motion_path']).parent.name)
    for entry in state.get('generation_conflicts', []):
        if isinstance(entry, dict):
            keep.add(entry.get('token'))
    keep.add(_scene_running(service).get((pid, scene_id)))
    for folder in base.iterdir():
        if (not folder.is_dir() or folder.is_symlink() or getattr(folder, 'is_junction', lambda: False)()
                or not re.fullmatch(r'[a-f0-9]{24}', folder.name) or folder.name in keep):
            continue
        marker = folder / '.studio-motion-owned.json'
        try:
            record = read_json(marker, {})
            if not isinstance(record, dict) or record.get('project_id') != pid or record.get('scene_id') != scene_id or record.get('token') != folder.name:
                continue
            files = record.get('files', [])
            if not isinstance(files, list):
                continue
            for name in files:
                if not isinstance(name, str) or not re.fullmatch(r'(?:scene\.json|selected\.npz|source\.(?:npz|bvh|fbx)|import\.json|motion_00(?:_steps_adjusted_[a-f0-9]{12})?\.npz|boundary-[a-f0-9]{12}\.npz|step-quality\.json|manifest\.json|request\.json|worker\.log|(?:pose|camera)(?:-samples)?-[a-f0-9]{12}\.json|(?:main|side)(?:-still)?-[a-f0-9]{12}\.(?:mp4|png))', name):
                    continue
                item = folder / name
                if not item.is_symlink() and not getattr(item, 'is_junction', lambda: False)():
                    item.unlink(missing_ok=True)
            # Unknown files remain untouched, including any user-added data.
            if all(p.name == marker.name for p in folder.iterdir()):
                marker.unlink(missing_ok=True)
                folder.rmdir()
        except (OSError, ValueError, TypeError):
            continue


def shutdown(service):
    from .motion.film import shutdown as shutdown_film
    shutdown_film(service)
    with service.store.lock:
        event = getattr(service, '_motion_shutdown', None)
        if event is not None:
            event.set()
        threads = list(getattr(service, '_motion_threads', ()))
    for thread in threads:
        thread.join()


def render(service, pid, data):
    with service.store.lock:
        p, target = _checked(service.store, pid, data)
        if _mode(_current(target.get('motion') or {})) == 'free':
            from .motion_free_workspace import render as free_render
            return free_render(service, pid, data)
    from .storage import uid
    from .motion_config import get as motion_config
    config = motion_config(service)
    if not config['ready'] and not config['free_ready']:
        raise StudioError('Подключите установленный Kimodo в настройках Studio Motion. Недостаёт: ' + ', '.join(config['missing']), 409, code='motion_kimodo_unavailable', motion_config=config)
    root = Path(config['root'])
    index = data.get('scene_index', 0)
    with service.store.lock:
        project, target = _checked(service.store, pid, data)
        motion = target.setdefault('motion', {})
        scene_id = identifier(target['id'])
        key = (pid, scene_id)
        if not hasattr(service, '_motion_shutdown'):
            service._motion_shutdown = threading.Event()
            service._motion_threads = set()
        if service._motion_shutdown.is_set():
            raise StudioError('Studio завершает работу.', 409)
        if key in _scene_running(service):
            raise StudioError('Рендер этой сцены уже выполняется.', 409)
        snapshot = _validate(motion.get('scene', DEFAULT))
        binding = _preview_binding(project, index, data)
        ratio = project.get('aspect_ratio', '16:9')
        from .resolution import project_dimensions
        preview_size = project_dimensions(project)
        token = uid()
        _running(service).add(token)
        _scene_running(service)[key] = token
        if motion.get('render', {}).get('status') == 'completed':
            motion['previous_render'] = motion['render']
        motion['render'] = {'status': 'running', 'token': token}
        service.store.save(project, 'motion_render_queued')

    def worker():
        result = None
        marker = folder = None
        try:
            from .motion.kimodo_scene import create_scene, update_scene, render_scene
            source = root / 'scenes' / 'phone-palm'
            python = root / 'env' / 'Scripts' / 'python.exe'
            folder = service.store.project_dir(pid) / 'motion' / scene_id / token
            if not config['ready']:
                from .motion.phone_starter import ensure_phone_actor, ensure_phone_motion
                cancelled = lambda: service._motion_shutdown.is_set() or (getattr(service, 'closing', None) and service.closing.is_set())
                ensure_phone_actor(root, cancelled=cancelled)
                if not (source / 'selected.npz').is_file():
                    source = service.store.project_dir(pid) / 'motion' / scene_id / 'phone-starter'
                    ensure_phone_motion(root, source, cancelled=cancelled)
            create_scene(source, folder)
            from .storage import atomic_json
            marker = folder / '.studio-motion-owned.json'
            record = {'project_id': pid, 'scene_id': scene_id, 'token': token, 'files': ['scene.json', 'selected.npz']}
            atomic_json(marker, record)
            update_scene(folder, snapshot)
            output = render_scene(folder, python, kimodo_root=root, preview_size=preview_size, cancelled=lambda: service._motion_shutdown.is_set() or (getattr(service, 'closing', None) and service.closing.is_set()))
            result = {'status': 'completed', 'token': token, 'aspect_ratio': ratio, 'frame_size': list(preview_size),
                      'main': str(Path(output['main']).relative_to(service.store.project_dir(pid))),
                      'side': str(Path(output['side']).relative_to(service.store.project_dir(pid)))}
            if binding is not None:
                result['target'] = binding
            for name in ('camera_samples', 'main_still', 'side_still'):
                if output.get(name):
                    result[name] = str(Path(output[name]).relative_to(service.store.project_dir(pid)))
            record['files'].extend(Path(value).name for value in output.values() if Path(value).parent.resolve() == folder.resolve())
            atomic_json(marker, record)
            (folder / 'selected.npz').unlink(missing_ok=True)
        except Exception as exc:
            result = {'status': 'failed', 'token': token, 'error': str(exc)[:2000]}
        finally:
            if (marker is not None and marker.is_file() and not marker.is_symlink()
                    and all(not p.is_symlink() and not getattr(p, 'is_junction', lambda: False)()
                            for p in (folder, folder.parent, folder.parent.parent))):
                try:
                    (folder / 'selected.npz').unlink(missing_ok=True)
                except OSError:
                    pass
            with service.store.lock:
                target = None
                try:
                    project = service.store.get(pid)
                    target = next((s for s in project['scenes'] if s.get('id') == scene_id), None)
                    if target is not None and target.get('motion', {}).get('render', {}).get('token') == token:
                        target['motion']['render'] = result
                        service.store.save(project, 'motion_render_finished')
                finally:
                    _running(service).discard(token)
                    if _scene_running(service).get(key) == token:
                        del _scene_running(service)[key]
                    service._motion_threads.discard(threading.current_thread())
                    if target is not None:
                        _cleanup(service, project, target)

    thread = threading.Thread(target=worker, name='studio-motion-render', daemon=True)
    with service.store.lock:
        service._motion_threads.add(thread)
        thread.start()
    return view(service, pid, index)


def apply(service, pid, data):
    from .media_inputs import upload_asset
    from .storage import contained
    index = data.get('scene_index', 0)
    with service.store.lock:
        project, target = _checked(service.store, pid, data)
        result = target.get('motion', {}).get('render', {})
        if 'preview_token' in data and data['preview_token'] != result.get('token'):
            raise StudioError('Предпросмотр изменился. Выберите актуальное движение.', 409, code='motion_preview_changed')
        binding = result.get('target')
        if binding is not None and binding != _target(project, index, data.get('take_id')):
            raise StudioError('Привязка предпросмотра изменилась. Обновите её и рассчитайте предпросмотр.', 409, code='motion_target_changed')
        if view(service, pid, index)['render'].get('status') != 'completed':
            raise StudioError('Сначала подготовьте видео движения для выбранного формата.', 409)
        path = contained(service.store.project_dir(pid), result['main'])
        if not path.is_file():
            raise StudioError('Видео движения не найдено. Повторите рендер.', 404)
        previous = next((a for a in project['references'] if a.get('motion_scene_id') == target['id']), None)
        selection = data.get('_long_motion_range')
        upload_id = 'motion_' + identifier(result['token']) + ('_long' if selection else '')
        if previous and (previous.get('upload_id') == upload_id or str(previous.get('upload_id', '')).startswith(upload_id + '_restore_')):
            from .media_inputs import asset_path
            if asset_path(service.store, pid, previous).is_file():
                return view(service, pid, index)
            # A missing prepared asset cannot be returned by upload idempotence.
            from .storage import uid
            upload_id += '_restore_' + uid()
        asset = upload_asset(service.store, pid, project['revision'], path, path.name, 'reference',
            replace_asset_id=previous['id'] if previous else None, motion_scene_id=target['id'], upload_id=upload_id,
            description='Use this video as the motion reference for the subject in this scene. Preserve character appearance and clothing.',
            video_edit=({'role': 'motion', 'include_audio': False, 'long_motion': True, 'start': selection['start'], 'end': selection['end']} if selection else {'role': 'motion', 'include_audio': False}))
    return view(service, pid, index)


def action(service, pid, data, name):
    if name == 'analyze_boundary':
        from .motion_anchors import analyze
        from .storage import contained
        index = data.get('scene_index', 0)
        with service.store.lock:
            project, target = _checked(service.store, pid, data)
            scene_id = target['id']
            boundary = _boundary(service, project, index, data.get('take_id'))
            parent = boundary['parent_take_id']
            url = boundary.get('video_url')
            prefix = f'/media/{pid}/'
            if not url or not url.startswith(prefix):
                raise StudioError('Видео родительского дубля недоступно. Настройте позу по доступному кадру вручную.', 409)
            video = contained(service.store.project_dir(pid), url[len(prefix):])
        result = analyze(video, sample_fps=4, tail_seconds=1)
        result['parent_take_id'] = parent
        result['notice'] = ('Положение суставов оценено по видео. Сверьте точки с кадром; 3D-координаты и ракурс приблизительны.'
                            if result.get('status') == 'ok' else
                            'Не удалось надёжно распознать позу. Настройте её и ракурс вручную.')
        with service.store.lock:
            project = service.store.get(pid)
            target = _scene(project, index)
            if target.get('id') != scene_id or _parent(project, index, data.get('take_id')) != parent:
                raise StudioError('Цель изменилась во время анализа. Откройте нужную часть и повторите.', 409, code='motion_target_changed')
            target.setdefault('motion', {})['boundary_observation'] = result
            service.store.save(project, 'motion_boundary_observed')
        return view(service, pid, index, data.get('take_id'))
    if name == 'use_parent_camera':
        with service.store.lock:
            project, target = _checked(service.store, pid, data)
            index = data.get('scene_index', 0)
            point = _boundary(service, project, index, data.get('take_id')).get('camera_point')
            if not point:
                raise StudioError('Камера предыдущей постановки неизвестна. Настройте её по кадру вручную.', 409)
            current = _current(target.get('motion') or {})
            points = [point] + [p for p in current.get('camera_points', []) if p.get('time') != 0]
            patch = {'camera_points': points}
            if _mode(current) == 'free':
                patch['camera_follow'] = False
            return change(service, pid, {**data, 'patch': patch}, 'patch')
    if name in ('library_trash','library_restore'):
        from .motion.library import set_trashed
        return set_trashed(service,pid,data,name=='library_trash')
    if name == 'library_duplicate':
        from .motion.library import duplicate
        return duplicate(service,pid,data)
    if name in ('import_select', 'import_range'):
        from .motion_import import start
        from .storage import contained
        with service.store.lock:
            project, target = _checked(service.store, pid, data)
            state = target.get('motion', {})
            if name == 'import_select':
                pending = state.get('generation', {})
                if pending.get('status') != 'needs_selection' or not pending.get('pending_path'):
                    raise StudioError('Нет импорта, ожидающего выбора дубля.', 409)
                take = data.get('take')
                if not any(row.get('name') == take for row in pending.get('takes', []) if isinstance(row, dict)):
                    raise StudioError('Выберите дубль из списка.')
                path = pending['pending_path']
                filename = pending.get('filename', '')
            else:
                imported = state.get('import') or {}
                path = imported.get('source_path')
                if not isinstance(path, str): raise StudioError('Исходник движения не найден.', 404)
                filename = imported.get('filename', '')
                take = imported.get('take')
            source = contained(service.store.project_dir(pid), path)
            if not source.is_file() or source.is_symlink(): raise StudioError('Исходник импорта недоступен.', 404)
        with source.open('rb') as stream:
            result = start(service, pid, {**data, 'take':take, 'filename':filename or source.name}, stream, source.stat().st_size)
        if name == 'import_select':
            source.unlink(missing_ok=True)
            try: source.parent.rmdir()
            except OSError: pass
        return result
    if name == 'import':
        from .motion_import import start
        from .storage import contained
        resource = data.get('resource')
        if not isinstance(resource, str) or not resource:
            raise StudioError('Укажите путь файла внутри проекта.')
        path = contained(service.store.project_dir(pid), resource)
        if not path.is_file() or path.is_symlink():
            raise StudioError('Файл движения в проекте не найден.', 404)
        with path.open('rb') as stream:
            return start(service, pid, {**data, 'filename': path.name}, stream, path.stat().st_size)
    if name == 'format':
        from .resolution import aspect_pair
        ratio = data.get('aspect_ratio')
        aspect_pair(ratio)
        with service.store.lock:
            project, target = _checked(service.store, pid, data)
            if any(key[0] == pid for key in _scene_running(service)) or any((x.get('motion') or {}).get('story_status', {}).get('status') in ('planning', 'planning_edit') and (x.get('motion') or {}).get('story_status', {}).get('token') in getattr(service, '_motion_story_tokens', set()) for x in project['scenes']):
                raise StudioError('Дождитесь окончания подготовки макета.', 409)
            project['aspect_ratio'] = ratio
            if ratio in ('16:9','9:16','1:1','4:3','3:4','3:2','2:3','19:9','21:9'): project['motion_exact_aspect'] = ratio
            else: project.pop('motion_exact_aspect', None)
            service.store.save(project, 'motion_format')
        return view(service, pid, data.get('scene_index', 0))
    if name == 'story_preview':
        from .motion.story import start
        return start(service,pid,data)
    if name == 'story_edit':
        from .motion.story import edit
        return edit(service,pid,data)
    if name == 'story_video':
        from .motion.film import start
        return start(service,pid,data)
    if name == 'story_video_cancel':
        from .motion.film import cancel
        return cancel(service,pid,data)
    if name in ('generate', 'cancel', 'mode', 'plan'):
        from .motion_free_workspace import action as free_action
        return free_action(service, pid, data, name)
    if name == 'video':
        from .motion.video_take import start
        return start(service, pid, data)
    if name in ('save', 'patch', 'undo'):
        return change(service, pid, data, name)
    if name == 'render':
        return render(service, pid, data)
    if name == 'apply':
        return apply(service, pid, data)
    if name == 'direct':
        from .motion.direction import direct
        return direct(service, pid, data)
    raise StudioError('Неизвестное действие Studio Motion.')


def list_motions(service, trashed=False):
    """List saved motion scenes, including both modes in ordinary projects."""
    result = []
    with service.store.lock:
        for row in service.store.list(public=True):
            if row.get('status') == 'corrupt':
                continue
            try:
                project = service.store.get(row['id'])
            except StudioError:
                continue
            for index, scene in enumerate(project.get('scenes', [])):
                motion = scene.get('motion')
                if not isinstance(motion, dict) or not motion:
                    continue
                if bool(motion.get('library_trashed_at')) != trashed:
                    continue
                current = _current(motion)
                from .motion.library import card, preview_state
                details={**card(project,scene,motion),**preview_state(service.store,project,scene,motion)}
                thumbnail = None
                from .storage import contained
                for key, version in (('render', 'current'), ('previous_render', 'previous')):
                    render = motion.get(key)
                    if not isinstance(render, dict) or render.get('status') != 'completed' or not isinstance(render.get('main_still'), str) or not render['main_still']:
                        continue
                    try:
                        if not contained(service.store.project_dir(project['id']), render['main_still']).is_file():
                            continue
                    except (StudioError, OSError, ValueError):
                        continue
                    params = {'project_id': project['id'], 'scene_index': index, 'view': 'main_still', 'version': version}
                    if render.get('token'):
                        params['v'] = str(render['token'])
                    thumbnail = '/api/motion/file?' + urlencode(params)
                    break
                result.append({'project_id': project['id'], 'project_title': project.get('title', ''),
                               'scene_index': index, 'scene_count': len(project['scenes']),
                               'scene_title': scene.get('title') or scene.get('description') or '',
                               'mode': _mode(current), 'description': (current.get('source_text') or next((part.get('text', '') for part in current.get('segments', []) if isinstance(part, dict) and part.get('text')), '')) if isinstance(current, dict) else '',
                               'updated_at': project.get('updated_at', ''), **details, **({'main_still_url': thumbnail} if thumbnail else {})})
    return result


def create_motion(service, example=False):
    with service.store.lock:
        idea = 'Турист в жёлтой куртке у горного озера.'
        brief = idea + ' Стоя на месте, поднять обе руки через стороны, задержаться и опустить.'
        project = service.store.create({'title': 'Пример Kimodo' if example else 'Движение',
                                        'idea': idea if example else '',
                                        'scene_count': 1, 'scene_duration': 5 if example else 8})
        project['scenes'][0]['motion'] = {'scene': copy.deepcopy(FREE_DEFAULT)}
        if example:
            project['scenes'][0]['motion']['story_draft'] = {'brief': brief, 'duration': 5}
        service.store.save(project, 'motion_create')
        return {'project_id': project['id'], 'scene_index': 0}


def route(handler, path, method):
    if path == '/api/motion/film' and method == 'GET':
        from .motion.film import view as film_view
        query=parse_qs(urlsplit(handler.path).query)
        try:
            pid=query['project_id'][0];index=int(query.get('scene_index',['0'])[0])
        except (KeyError,ValueError):
            raise StudioError('Укажите проект и сцену.')
        handler.send_json(film_view(handler.service,pid,index));return True
    if path == '/api/motion/list' and method == 'GET':
        trashed=parse_qs(urlsplit(handler.path).query).get('trashed')==['1']
        handler.send_json({'motions': list_motions(handler.service,trashed=trashed)})
        return True
    if path in ('/api/motion/library/trash','/api/motion/library/restore','/api/motion/library/duplicate') and method == 'POST':
        data=handler.json_body()
        name='library_'+path.rsplit('/',1)[-1]
        handler.send_json(action(handler.service,data.get('project_id'),data,name));return True
    if path == '/api/motion/create' and method == 'POST':
        data = handler.json_body()
        handler.send_json(create_motion(handler.service, example=data.get('example') == 'kimodo'))
        return True
    if path == '/api/motion/install' and method == 'POST':
        from .motion_install import start
        handler.send_json(start(handler.service, handler.json_body()))
        return True
    if path == '/api/motion/config':
        from .motion_config import get, set_root
        if method == 'GET':
            handler.send_json(get(handler.service))
            return True
        if method == 'POST':
            handler.send_json(set_root(handler.service, handler.json_body()))
            return True
    if path == '/api/motion' and method == 'GET':
        query = parse_qs(urlsplit(handler.path).query)
        try:
            pid = query['project_id'][0]
            index = int(query.get('scene_index', ['0'])[0])
        except (KeyError, ValueError):
            raise StudioError('Укажите проект и сцену.')
        handler.send_json(view(handler.service, pid, index, query.get('take_id', [None])[0]))
        return True
    if path == '/api/motion/import' and method == 'POST':
        query = parse_qs(urlsplit(handler.path).query)
        try:
            data = {'revision': int(query['revision'][0]), 'scene_index': int(query.get('scene_index', ['0'])[0]), 'filename': query['filename'][0]}
            if query.get('take'): data['take'] = query['take'][0]
            for key in ('start', 'end'):
                if query.get(key): data[key] = float(query[key][0])
            pid = query['project_id'][0]
        except (KeyError, ValueError):
            raise StudioError('Укажите проект, сцену, ревизию и имя файла.')
        from .motion_import import start
        handler.close_connection = True
        handler.send_json(start(handler.service, pid, data, handler.rfile, handler.body_length(None)))
        return True
    if path == '/api/motion/action' and method == 'POST':
        data = handler.json_body()
        handler.send_json(action(handler.service, data.get('project_id'), data, data.get('action')))
        return True
    if path in ('/api/motion/camera', '/api/motion/pose') and method == 'GET':
        from .storage import contained, read_json
        query = parse_qs(urlsplit(handler.path).query)
        try:
            pid = query['project_id'][0]
            index = int(query.get('scene_index', ['0'])[0])
        except (KeyError, ValueError):
            raise StudioError('Укажите проект и сцену.')
        version = query.get('version', ['current'])[0]
        if version not in ('current', 'previous'):
            raise StudioError('Неизвестная версия видео.')
        rendered = view(handler.service, pid, index)['previous_render' if version == 'previous' else 'render']
        field = 'pose_samples' if path.endswith('/pose') else 'camera_samples'
        if rendered.get('status') != 'completed' or not rendered.get(field):
            raise StudioError('Данные предпросмотра не найдены.', 404)
        samples = read_json(contained(handler.service.store.project_dir(pid), rendered[field]))
        if isinstance(samples, list) and field == 'camera_samples':
            samples = {'camera_points': samples}
        if not isinstance(samples, dict):
            raise StudioError('Данные предпросмотра повреждены.', 409)
        handler.send_json(samples)
        return True
    if path == '/api/motion/file' and method == 'GET':
        from .storage import contained
        q = parse_qs(urlsplit(handler.path).query)
        try:
            pid, index, which = q['project_id'][0], int(q.get('scene_index', ['0'])[0]), q['view'][0]
        except (KeyError, ValueError):
            raise StudioError('Укажите проект, сцену и ракурс.')
        if which not in ('main', 'side', 'main_still', 'side_still'):
            raise StudioError('Неизвестный ракурс.')
        version = q.get('version', ['current'])[0]
        if version not in ('current', 'previous'):
            raise StudioError('Неизвестная версия видео.')
        value = view(handler.service, pid, index)['previous_render' if version == 'previous' else 'render']
        if value.get('status') != 'completed' or not value.get(which):
            raise StudioError('Видео не найдено.', 404)
        handler.file(contained(handler.service.store.project_dir(pid), value[which]), media=True)
        return True
    return False
