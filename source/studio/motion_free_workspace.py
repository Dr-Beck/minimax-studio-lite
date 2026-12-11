"""Project-scoped text-to-motion and preview jobs for Studio Motion."""
import copy
import threading
from pathlib import Path

from .storage import StudioError, atomic_json, contained, identifier, uid
from . import motion_workspace as ws


def mode(service, pid, data):
    selected = data.get('mode')
    if selected not in ('free', 'phone'):
        raise StudioError('Выберите режим движения.')
    with service.store.lock:
        project, target = ws._checked(service.store, pid, data)
        state = target.setdefault('motion', {})
        old = copy.deepcopy(ws._current(state))
        old_mode = ws._mode(old)
        if old_mode != selected:
            variants = state.setdefault('variants', {})
            variants[old_mode] = {key: copy.deepcopy(state[key]) for key in ('scene', 'render', 'previous_render', 'motion_path', 'motion_segments', 'motion_quality', 'import') if key in state}
            history = state.setdefault('undo', [])
            history.append(old)
            del history[:-30]
            for key in ('scene', 'render', 'previous_render', 'motion_path', 'motion_segments', 'motion_quality', 'import'):
                state.pop(key, None)
            state.update(copy.deepcopy(variants.get(selected, {})))
            state.setdefault('scene', copy.deepcopy(ws.FREE_DEFAULT if selected == 'free' else ws.DEFAULT))
            service.store.save(project, 'motion_mode')
    return ws.view(service, pid, data.get('scene_index', 0))


def _config(service):
    from .motion_config import get
    config = get(service)
    if not config.get('free_ready', False):
        raise StudioError('Подключите установленный Kimodo. Недостаёт: ' + ', '.join(config.get('free_missing', [])), 409,
                          code='motion_kimodo_unavailable', motion_config=config)
    return Path(config['root'])



def _render_config(service):
    from .motion_config import get
    config = get(service)
    root = Path(config.get('import_root') or config.get('root') or '.')
    missing = config.get('import_missing', [])
    if not config.get('import_ready'):
        raise StudioError('Для просмотра подключите Kimodo: ' + ', '.join(missing), 409, code='motion_kimodo_unavailable', motion_config=config)
    return root

def _events(service):
    if not hasattr(service, '_motion_cancel'):
        service._motion_cancel = {}
    return service._motion_cancel


def cancel(service, pid, data):
    index = data.get('scene_index', 0)
    with service.store.lock:
        project, target = ws._checked(service.store, pid, data)
        running = target.get('motion', {}).get('generation', {})
        if running.get('status') == 'needs_selection' and running.get('operation') == 'import':
            from .storage import contained
            token = running.get('token', '')
            source = contained(service.store.project_dir(pid), running.get('pending_path', ''))
            expected = service.store.project_dir(pid) / 'motion' / identifier(target['id']) / token
            if len(token) == 24 and all(c in '0123456789abcdef' for c in token) and source.parent == expected and source.name == 'source.fbx' and not source.is_symlink():
                source.unlink(missing_ok=True)
                try: expected.rmdir()
                except OSError: pass
            running.update(status='cancelled', phase='cancelled')
            running.pop('pending_path', None)
            service.store.save(project, 'motion_import_cancelled')
            return ws.view(service, pid, index)
        event = _events(service).get(running.get('token'))
        if event is None:
            raise StudioError('Нет выполняющейся генерации движения.', 409)
        event.set()
        running['status'] = 'cancelling'
        service.store.save(project, 'motion_cancelling')
    return ws.view(service, pid, index)


def _start(service, pid, data, generating):
    root = _config(service) if generating else _render_config(service)
    index = data.get('scene_index', 0)
    with service.store.lock:
        project, target = ws._checked(service.store, pid, data)
        state = target.setdefault('motion', {})
        scene = copy.deepcopy(ws._current(state))
        if ws._mode(scene) != 'free':
            raise StudioError('Выберите свободную сцену движения.', 409)
        if generating:
            for key in ('segments', 'prop', 'source_text'):
                if key in data:
                    scene[key] = copy.deepcopy(data[key])
        scene = ws._validate(scene)
        ratio = project.get('aspect_ratio', '16:9')
        from .resolution import project_dimensions
        preview_size = project_dimensions(project)
        binding = ws._preview_binding(project, data.get('scene_index', 0), data)
        parent_motion = ws._boundary_motion_path(service, project, index, data.get('take_id')) if generating and binding else None
        story = state.get('story')
        story_actions = story.get('actions', []) if isinstance(story, dict) else []
        independent_beats = bool(story_actions and len(story_actions) == len(scene['segments']) and
                                 all(isinstance(a, dict) and a.get('motion_text') == s['text'] for a, s in zip(story_actions, scene['segments'])))
        if generating and not scene['segments']:
            raise StudioError('Опишите движение и его длительность.')
        gpu_index = data.get('gpu_index')
        if gpu_index is not None and (type(gpu_index) is not int or gpu_index < 0):
            raise StudioError('Выберите номер GPU или автоматический выбор.')
        source = state.get('motion_path')
        if not generating and not state.get('import') and state.get('motion_segments') is not None and state['motion_segments'] != scene['segments']:
            return _start(service, pid, data, True)
        if not generating and not source:
            raise StudioError('Сначала создайте движение по описанию.', 409)
        if not hasattr(service, '_motion_shutdown'):
            service._motion_shutdown = threading.Event()
            service._motion_threads = set()
        if service._motion_shutdown.is_set():
            raise StudioError('Studio завершает работу.', 409)
        scene_id = identifier(target['id'])
        key = (pid, scene_id)
        if key in ws._scene_running(service):
            raise StudioError('Сцена движения уже обрабатывается.', 409)
        if generating and scene != ws._current(state):
            history = state.setdefault('undo', [])
            history.append(copy.deepcopy(ws._current(state)))
            del history[:-30]
            state['scene'] = copy.deepcopy(scene)
        token = uid()
        ws._running(service).add(token)
        ws._scene_running(service)[key] = token
        event = threading.Event()
        _events(service)[token] = event
        if state.get('render', {}).get('status') == 'completed':
            state['previous_render'] = state['render']
        state['render'] = {}
        previous_generation = state.get('generation', {})
        story_status = state.get('story_status', {})
        completed_story = (story_status.get('status') == 'generating'
                           and story_status.get('generation_token')
                           and story_status.get('generation_token') == previous_generation.get('token')
                           and previous_generation.get('status') == 'completed')
        state['generation'] = {'status': 'running', 'phase': 'generating' if generating else 'rendering', 'token': token}
        if state.get('story') and (story_status.get('status') in ('edited','planned') or completed_story):
            state['story_status']={'status':'generating','generation_token':token}
        if not generating and isinstance(state.get('motion_quality'), dict):
            state['generation'].update(copy.deepcopy(state['motion_quality']))
        service.store.save(project, 'motion_generate_start')

    def worker():
        result = None
        folder = None
        marker = None
        output = None
        quality = {}
        source_relative = source
        cancelled = lambda: event.is_set() or service._motion_shutdown.is_set() or (getattr(service, 'closing', None) and service.closing.is_set())
        try:
            project_dir = service.store.project_dir(pid)
            folder = project_dir / 'motion' / scene_id / token
            if generating:
                from .motion.from_text import generate
                generated = generate(scene['segments'], folder, kimodo_root=root, cancelled=cancelled,
                                     **({'gpu_index': gpu_index} if gpu_index is not None else {}),
                                     **({'independent_beats': True} if independent_beats else {}),
                                     **({'source_text': scene['source_text']} if scene.get('source_text') else {}))
                if isinstance(generated.get('segments'), list):
                    quality['effective_segments'] = copy.deepcopy(generated['segments'])
                if isinstance(generated.get('preparation'), dict):
                    quality['preparation'] = copy.deepcopy(generated['preparation'])
                if isinstance(generated.get('gpu'), dict):
                    quality['gpu'] = copy.deepcopy(generated['gpu'])
                if isinstance(generated.get('step_quality'), dict):
                    quality['step_quality'] = copy.deepcopy(generated['step_quality'])
                if isinstance(generated.get('step_adjustment'), dict):
                    quality['step_adjustment'] = {k: copy.deepcopy(v) for k, v in generated['step_adjustment'].items() if k not in ('motion_path', 'original_motion_path')}
                motion_path = Path(generated['motion_path']).resolve()
                if motion_path.parent != folder.resolve():
                    raise StudioError('Генератор вернул файл вне задания.')
                source_relative = str(motion_path.relative_to(project_dir))
            else:
                folder.mkdir(parents=True, exist_ok=False)
                motion_path = contained(project_dir, source_relative)
                if not motion_path.is_file():
                    raise StudioError('Исходное движение не найдено. Создайте его снова.', 404)
            if parent_motion is not None:
                # The parent source is only a guide: H3 may have changed the pose.
                # Preserve both original motions and make a separate derived file.
                from .motion.kimodo_scene import _run
                stitched = folder / ('boundary-' + uid()[:12] + '.npz')
                try:
                    _run([str(root / 'env' / 'Scripts' / 'python.exe'), '-B',
                          str(Path(__file__).parent / 'motion' / 'boundary_stitch_worker.py'),
                          str(parent_motion), str(motion_path), str(stitched)], root, cancelled)
                    if not stitched.is_file():
                        raise ValueError('Нет результата перехода.')
                    motion_path = stitched
                    source_relative = str(stitched.relative_to(project_dir))
                    quality['boundary'] = {'status': 'applied', 'parent_take_id': binding['parent_take_id'],
                        'notice': 'Начало смешано с сохранённой постановкой родителя. Сверьте его с готовым видео.'}
                except InterruptedError:
                    raise
                except Exception:
                    stitched.unlink(missing_ok=True)
                    quality['boundary'] = {'status': 'unavailable', 'parent_take_id': binding['parent_take_id'],
                        'notice': 'Не удалось совместить постановки. Сверьте позу с видео и поправьте вручную.'}
            marker = folder / '.studio-motion-owned.json'
            record = {'project_id': pid, 'scene_id': scene_id, 'token': token,
                      'files': [x.name for x in folder.iterdir() if x.is_file() and not x.is_symlink()]}
            atomic_json(marker, record)
            with service.store.lock:
                current = service.store.get(pid)
                selected = next((x for x in current['scenes'] if x.get('id') == scene_id), None)
                if selected and selected.get('motion', {}).get('generation', {}).get('token') == token:
                    selected['motion']['generation']['phase'] = 'rendering'
                    service.store.save(current, 'motion_rendering')
            if cancelled():
                raise InterruptedError('Генерация движения отменена.')
            from .motion.generic_scene import render_motion
            output = render_motion(motion_path, scene, folder, root / 'env' / 'Scripts' / 'python.exe', kimodo_root=root, preview_size=preview_size, cancelled=cancelled)
            if cancelled():
                raise InterruptedError('Генерация движения отменена.')
            result = {'status': 'completed', 'token': token, 'motion_path': source_relative, 'aspect_ratio': ratio, 'frame_size': list(preview_size)}
            if binding is not None:
                result['target'] = binding
            for k in ('main', 'side', 'main_still', 'side_still', 'camera_samples', 'pose_samples'):
                if output.get(k):
                    path = Path(output[k]).resolve()
                    if path.parent != folder.resolve():
                        raise StudioError('Рендерер вернул файл вне задания.')
                    result[k] = str(path.relative_to(project_dir))
                    record['files'].append(path.name)
            if not result.get('main'):
                raise StudioError('Рендерер не создал видео предпросмотра.')
            atomic_json(marker, record)
        except Exception as exc:
            result = {'status': 'cancelled' if cancelled() else 'failed', 'token': token, 'error': str(exc)[:2000]}
        finally:
            with service.store.lock:
                try:
                    current = service.store.get(pid)
                    selected = next((x for x in current['scenes'] if x.get('id') == scene_id), None)
                    if selected is not None:
                        state = selected.get('motion', {})
                        gen = state.get('generation', {})
                        if gen.get('token') == token:
                            if ws._current(state) != scene:
                                gen.update(status='conflict', error='Постановка изменилась во время генерации. Результат не применён.')
                                if source_relative:
                                    gen['motion_path'] = source_relative
                                    state.setdefault('generation_conflicts', []).append({'token': token, 'motion_path': source_relative, 'scene': copy.deepcopy(scene)})
                            else:
                                # A preview failure never discards freshly generated motion.
                                if source_relative:
                                    state['motion_path'] = source_relative
                                    if generating:
                                        state.pop('import', None)
                                        state['motion_segments'] = copy.deepcopy(scene['segments'])
                                        state['motion_quality'] = copy.deepcopy(quality)
                                        gen.update(copy.deepcopy(quality))
                                if result['status'] == 'completed':
                                    state['render'] = result
                                    gen.update(status='completed', phase='completed')
                                else:
                                    gen.update(status=result['status'], error=result.get('error', ''))
                            service.store.save(current, 'motion_generated')
                finally:
                    ws._running(service).discard(token)
                    if ws._scene_running(service).get(key) == token:
                        del ws._scene_running(service)[key]
                    _events(service).pop(token, None)
                    service._motion_threads.discard(threading.current_thread())
                    if 'selected' in locals() and selected is not None:
                        ws._cleanup(service, current, selected)

    thread = threading.Thread(target=worker, name='studio-motion-free', daemon=True)
    with service.store.lock:
        service._motion_threads.add(thread)
        thread.start()
    return ws.view(service, pid, index)


def render(service, pid, data):
    return _start(service, pid, data, False)


def action(service, pid, data, name):
    if name == 'plan':
        from .motion.from_text import prepare_text, validate_segments
        segments = data.get('segments')
        try:
            # The input describes the entire sequence, not one model segment.
            # The model's ten-second limit applies after splitting.
            if isinstance(segments, list) and len(segments) == 1 and isinstance(segments[0], dict):
                import math
                duration = segments[0].get('duration')
                if isinstance(duration, bool) or not isinstance(duration, (int, float)) or not math.isfinite(duration) or not .2 <= duration <= 80:
                    raise ValueError('Общая длительность плана должна быть от 0,2 до 80 секунд.')
                validate_segments([{**segments[0], 'duration': min(duration, 10)}])
            else:
                validate_segments(segments)
        except (ValueError, TypeError) as exc:
            raise StudioError(str(exc)) from exc
        if len(segments) != 1:
            return {'segments': copy.deepcopy(segments), 'recognized': False, 'notice': 'Пользовательские сегменты сохранены без изменений.'}
        original = prepare_text(segments[0]['text'], segments[0]['duration'])
        if original['recognized']:
            try:
                validate_segments(original['segments'])
                return original
            except ValueError:
                pass  # Long sequence requires a different split.
        # Explicit plan request only. Send no project context, settings or files.
        # Direct generation and the deterministic recognizer remain offline.
        import json
        from .motion.prompt_rules import RULES
        try:
            candidate = service.planner.call(RULES, json.dumps({
                'source_text': original['source_text'], 'duration': original['duration']
            }, ensure_ascii=False))
            proposed = candidate.get('segments') if isinstance(candidate, dict) else None
            validate_segments(proposed)
            if abs(sum(row['duration'] for row in proposed) - original['duration']) > 0.01:
                raise ValueError('Сумма длительностей не совпадает с заданной.')
        except (StudioError, ValueError, TypeError, AttributeError, OSError) as exc:
            notice = ('Сценарист недоступен или вернул некорректный план. Исходное описание сохранено без изменений. ' +
                      ('Перед запуском разделите его вручную на сегменты до 10 секунд.' if original['duration'] > 10
                       else 'Его можно исправить или запустить напрямую.'))
            return {**original, 'segments': copy.deepcopy(segments), 'recognized': False,
                    'status': 'writer_unavailable_or_invalid', 'notice': notice}
        return {**original, 'segments': copy.deepcopy(proposed), 'recognized': False, 'status': 'writer_proposal',
                'notice': 'Проверьте и при необходимости исправьте действия и длительности перед применением.'}
    if name == 'mode': return mode(service, pid, data)
    if name == 'cancel': return cancel(service, pid, data)
    return _start(service, pid, data, True)
