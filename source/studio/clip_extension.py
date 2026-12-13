"""Create an independently recoverable bookend from the clip editor."""
import math
import copy
import os

from .clip_edit import reference_roles, source_path
from .h3_prompt import validate_h3_prompt
from .media_inputs import asset_path, import_asset, input_contract
from .render_spec import render_timing
from .resolution import dimensions, image_aspect
from .storage import StudioError, contained


def copy_owner_alive(pid):
    if type(pid) is not int or pid <= 0:
        return True  # Unknown owner is not proof that copying stopped.
    if os.name != 'nt':
        try: os.kill(pid, 0); return True
        except ProcessLookupError: return False
        except PermissionError: return True
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = kernel.OpenProcess(0x1000, False, pid)
    if not handle:
        return ctypes.get_last_error() != 87  # Access denied is not evidence of exit.
    try:
        status = wintypes.DWORD()
        return not kernel.GetExitCodeProcess(handle, ctypes.byref(status)) or status.value == 259
    finally:
        kernel.CloseHandle(handle)


def launch(service, child, author, prompt=None, *, reuse_seed=False):
    if child.pop('notice', None) is not None:
        service.store.save(child, 'clip_extension_retry')
    if author == 'writer':
        child['clip_extension_author'] = 'writer'
        service.store.save(child, 'clip_extension_writer')
        return service.prepare_prompt(child['id'], 0, {'revision': child['revision'], 'reuse_seed': reuse_seed}, auto_render=True)
    if author != 'manual' or not isinstance(prompt, str) or not prompt.strip():
        raise StudioError('Выберите сценариста или укажите полный ручной H3-промпт.')
    inputs = input_contract(child, 0)
    validate_h3_prompt(prompt, inputs['picture_count'], video_count=inputs['video_count'],
                       audio_count=inputs['audio_count'], h3_mode=inputs['h3_mode'])
    child['scenes'][0]['prompt'] = prompt
    child['clip_extension_author'] = 'manual'
    service.store.save(child, 'clip_extension_manual_prompt')
    return service.render(child['id'], 0, {'revision': child['revision'], 'reuse_seed': reuse_seed})


def start(service, project_id, payload):
    side, seconds, text = payload.get('side'), payload.get('seconds'), payload.get('description', '')
    author = payload.get('author')
    if side not in ('intro', 'outro'):
        raise StudioError('Выберите начало или конец.')
    if type(seconds) not in (float, int) or not math.isfinite(seconds):
        raise StudioError('Укажите длительность новой части.')
    render_timing(seconds, 22)
    if author not in ('writer', 'manual', 'prepare'):
        raise StudioError('Выберите автора промпта: сценарист или ручной H3-промпт.')
    if not isinstance(text, str) or len(text) > 20000 or (author == 'writer' and not text.strip()):
        raise StudioError('Опишите действие в новой части.')
    if author == 'manual' and (not isinstance(payload.get('prompt'), str) or not payload['prompt'].strip()):
        raise StudioError('Введите полный ручной H3-промпт.')
    color, use_source = True, payload.get('use_source_reference', True)
    if type(use_source) is not bool:
        raise StudioError('Проверьте выбор исходного видеореференса.')
    with service.store.lock:
        parent = service.clip_editor.checked(project_id, payload)
        if parent.get('active_job_id'):
            raise StudioError('Дождитесь завершения текущего действия.', 409)
        videos = sum(ref.get('kind') == 'video' for ref in parent.get('references', [])) + int(use_source)
        if videos > 3:
            raise StudioError('Можно использовать до трёх видеореференсов. Снимите один или отключите исходник как референс.', 409)
        source = parent['clip_editor']['source']
        # The import below hashes the copied bytes against the pinned source.
        # Do not hold the project lock while hashing/copying a large movie.
        original = source_path(service.store, parent)
        mp = payload.get('resolution_mp', parent['clip_editor'].get('resolution_mp') or .6)
        aspect = image_aspect(source['width'], source['height'])
        dimensions(aspect, mp)
        from .generation_options import validate_options
        selected_lora = parent['clip_editor'].get('lora')
        if selected_lora is None:
            selected_lora = {key.removeprefix('h3_'): value for key, value in service.settings.get().items()
                             if key in ('h3_extra_lora', 'h3_extra_lora_strength', 'h3_extra_loras')}
        steps = payload.get('steps', parent['clip_editor'].get('generation_steps', 6))
        validate_options({'steps': steps, 'generation': selected_lora})
        child = service.store.create({'title': (parent['title'][:95] + (' — начало' if side == 'intro' else ' — конец')),
            'scene_count': 1, 'scene_duration': seconds, 'aspect_ratio': aspect, 'resolution_mp': mp})
        from .author_context import request_id
        if request_id.get():child['clip_extension_request_id'] = request_id.get()
        child['clip_extension_parent'] = {'project_id': project_id, 'source_sha256': source['sha256']}
        child['clip_extension_author'] = author
        child['clip_extension_side'] = side
        child['clip_extension_preparation'] = 'copying'
        child['clip_extension_copy_owner'] = os.getpid()
        service.store.save(child, 'clip_extension_created')
        parent['clip_editor'].setdefault('extensions', []).append(child['id'])
        service.store.save(parent, 'clip_extension_linked')
        child['clip_extension_parent_revision'] = parent['revision']
    try:
        source_asset = import_asset(service.store, child, original, source['name'], 'source_video')
        if source_asset['sha256'] != source['sha256']:
            raise StudioError('Исходник изменился во время копирования. Повторите открытие.', 409)
        roles = reference_roles(parent)
        if use_source:
            child['references'].append(dict(source_asset, description=('Source video tail: subject and motion reference immediately before the new ending.' if side == 'outro' else 'Source video head: subject and motion reference immediately after the new beginning.'), reference_role='motion'))
        for ref in parent.get('references', []):
            if ref.get('kind') not in ('image', 'video'):
                continue
            item = import_asset(service.store, child, asset_path(service.store, project_id, ref), ref['name'], 'reference')
            if ref.get('sha256') and item['sha256'] != ref['sha256']:
                raise StudioError('Референс изменился при копировании. Проверьте файл и повторите запуск.', 409)
            item['description'] = roles.get(ref['id'], {}).get('description') or ref.get('description') or ref['name']
            item['reference_role'] = ref.get('reference_role', 'reference')
            child['references'].append(item)
        scene = child['scenes'][0]
        scene['refmods'] = copy.deepcopy(parent['scenes'][0].get('refmods', []))
        scene.update(generation_mode=side, keyframe_model='ref2va', media={'source_video': source_asset},
                     description=text.strip() or 'Ручной H3-промпт', _bookend_auto_color=color)
        scene['steps'] = steps
        for key in ('seed', 'seed_mode'):
            scene[key] = payload.get(key, parent['scenes'][0].get(key, scene.get(key)))
        if selected_lora:
            scene['generation'] = selected_lora.copy()
        child['idea'] = text.strip() or 'Ручной H3-промпт'
        child['plan'] = child['idea']; child['plan_approved'] = True
        service.store.validate_project(child)
        child['clip_extension_preparation'] = 'ready'
        child.pop('clip_extension_copy_owner', None)
        service.store.save(child, 'clip_extension_prepared')
        result = ({'prepared': True, 'inputs': input_contract(child, 0), 'revision': child['revision']}
                  if author == 'prepare' else launch(service, child, author, payload.get('prompt')))
    except Exception as exc:
        child['clip_extension_preparation'] = 'ready' if child.get('clip_extension_preparation') == 'ready' else 'failed'
        child.pop('clip_extension_copy_owner', None)
        child['notice'] = 'Подготовка или запуск не завершены: ' + str(exc)
        child['status'] = 'error'
        service.store.save(child, 'clip_extension_failed')
        raise
    return {**result, 'extension_project_id': child['id'], 'parent_revision': parent['revision'], 'source_seconds': source['video_duration'],
            'new_seconds': seconds, 'estimated_total_seconds': source['video_duration'] + seconds}


def retry(service, project_id, payload):
    with service.store.lock:
        parent = service.clip_editor.checked(project_id, payload)
        child_id = payload.get('extension_project_id')
        if child_id not in parent['clip_editor'].get('extensions', []):
            raise StudioError('Расширение этого ролика не найдено.', 404)
        child = service.store.get(child_id)
        if child.get('clip_extension_preparation') != 'ready':
            raise StudioError('Материалы не были подготовлены. Исправьте причину и запустите новое расширение.', 409)
        if child.get('active_job_id'):
            active = service.jobs.get(child['active_job_id'], {})
            if active.get('status') in ('queued', 'running', 'cancelling'):
                raise StudioError('Расширение уже выполняется.', 409)
        jobs = [j for j in service.jobs.values() if j.get('project_id') == child_id]
        if any(j.get('status') in ('queued', 'running', 'cancelling') for j in jobs):
            raise StudioError('Расширение уже выполняется.', 409)
        if any(j.get('kind') == 'render' and j.get('status') == 'completed' for j in jobs) or any(
                t.get('status') == 'completed' for t in child['scenes'][0].get('takes', [])):
            raise StudioError('Результат уже готов. Для нового дубля запустите новое расширение.', 409)
        recoverable = next((j for j in reversed(jobs) if j.get('submitted') or j.get('engine_prompt_completed') or
                            service.sample_recovery_available(j)), None)
        if recoverable:
            raise StudioError('Результат предыдущего задания может быть восстановлен. Используйте reconnect, не запускайте повторную генерацию.',
                              409, job_id=recoverable['id'])
        if jobs and payload.get('retry_failed') is not True:
            raise StudioError('Предыдущее задание завершилось без результата. Для повторного запуска явно укажите retry_failed=true.', 409)
        retry_generation = bool(jobs or child.get('notice') or child.get('status') == 'error')
        if retry_generation:
            # Failures in preparation may precede take creation. Record the
            # prior seed in a temporary history and choose once for this retry.
            from .seed_options import resolve_video_attempt
            scene = child['scenes'][0]
            attempt = copy.deepcopy(scene)
            attempt.setdefault('takes', []).append({'seed':scene['seed'],'status':'failed'})
            scene['seed'] = resolve_video_attempt(attempt, retake=True)
            service.store.save(child, 'clip_extension_retry_seed')
        return launch(service, child, payload.get('author'), payload.get('prompt'), reuse_seed=retry_generation)


def check_copy(service, project_id, payload):
    with service.store.lock:
        parent = service.clip_editor.checked(project_id, payload)
        child_id = payload.get('extension_project_id')
        if child_id not in parent['clip_editor'].get('extensions', []):
            raise StudioError('Расширение этого ролика не найдено.', 404)
        child = service.store.get(child_id)
        if child.get('clip_extension_preparation') != 'copying':
            return {'state': child.get('clip_extension_preparation')}
        if copy_owner_alive(child.get('clip_extension_copy_owner')):
            raise StudioError('Процесс копирования ещё работает; дождитесь его завершения.', 409)
        child.update(clip_extension_preparation='failed', status='error',
                     notice='Копирование прервалось после завершения процесса Studio. Материалы сохранены; запустите новое расширение.')
        child.pop('clip_extension_copy_owner', None)
        service.store.save(child, 'clip_extension_copy_interrupted')
        return {'state': 'failed', 'extension_project_id': child_id}


def continue_from(service, project_id, payload):
    with service.store.lock:
        parent = service.clip_editor.checked(project_id, payload)
        child_id, take_id = payload.get('extension_project_id'), payload.get('take_id')
        if child_id not in parent['clip_editor'].get('extensions', []):
            raise StudioError('Результат этого ролика не найден.', 404)
        child = service.store.get(child_id)
        take = next((t for t in child['scenes'][0]['takes'] if t['id'] == take_id and t.get('status') == 'completed' and t.get('composite')), None)
        if not take:
            raise StudioError('Сначала дождитесь готового результата.', 409)
        path = contained(service.store.project_dir(child_id), f'takes/{take_id}/composite.mp4')
        with path.open('rb') as reader:
            result = service.clip_editor.import_stream(reader, path.stat().st_size, child['title'] + '.mp4')
        project = service.store.get(result['id'])
        project['scenes'][0]['refmods'] = copy.deepcopy(child['scenes'][0].get('refmods', []))
        if 'generation' in child['scenes'][0]:
            project['clip_editor']['lora'] = {key: copy.deepcopy(value) for key, value in child['scenes'][0]['generation'].items()
                                               if key in ('extra_lora', 'extra_lora_strength', 'extra_loras')}
        service.store.save(project, 'clip_extension_continue_settings')
        return service.clip_editor.view(project['id'])
