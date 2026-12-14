"""Create an independent editable video project without starting a render."""
import copy
import hashlib
import json
import math
import shutil

from .storage import (PROJECT_FIELDS, SCENE_FIELDS, StudioError, atomic_json, read_json,
                      available_folder, contained, identifier, new_scene, now,
                      revision_error, uid)


def lookup(service, project_id, payload, request_id):
    identifier(request_id)
    digest = hashlib.sha256(json.dumps([project_id, payload], sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    receipt = read_json(service.store.data / 'clone-requests' / (request_id + '.json'))
    if not receipt:
        return None
    if receipt.get('digest') != digest:
        raise StudioError('request_id уже использован с другими параметрами.', 409)
    published = contained(service.store.named_projects, receipt['folder'])
    if read_json(published / 'project.json', {}).get('id') == receipt['result']['project_id']:
        return receipt['result']
    return None


def clone(service, project_id, payload, *, console=None, request_id=None):
    store = service.store
    if not isinstance(payload, dict) or set(payload) - {'revision', 'title', 'resolution_mp', 'aspect_ratio', 'steps', 'authorize'}:
        raise StudioError('Некорректные параметры копирования.')
    if request_id is not None:
        identifier(request_id)
    digest = hashlib.sha256(json.dumps([project_id, payload], sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    with store.lock:
        receipt_path = store.data / 'clone-requests' / (request_id + '.json') if request_id else None
        result = lookup(service, project_id, payload, request_id) if request_id else None
        if result:
            return result
        original = store.get(project_id)
        if type(payload.get('revision')) is not int or payload['revision'] != original['revision']:
            raise revision_error(original, payload.get('revision'))
        if original.get('workspace') in ('audio', 'clip_edit', 'refmod'):
            raise StudioError('Копирование доступно для видеопроектов.', 409)
        project = {k: copy.deepcopy(original[k]) for k in PROJECT_FIELDS if k in original}
        for key in ('references', 'refmod_cast', '_agent_recipe', '_manual_plan', '_agent_source_aspect', 'motion_exact_aspect', 'experts', 'expert_settings', 'duration_mode', 'total_duration'):
            if key in original:
                project[key] = copy.deepcopy(original[key])
        title = payload.get('title', original['title'][:111] + ' — копия')
        if not isinstance(title, str) or not title.strip() or len(title) > 120:
            raise StudioError('Укажите название проекта длиной до 120 символов.')
        project.update(id=uid(), title=store.unique_title(title), auto_title=False, created_at=now(), updated_at=now(),
                       revision=1, state_revision=1, status='draft', plan_approved=False, exports=[], active_job_id=None)
        if 'resolution_mp' in payload:
            value = payload['resolution_mp']
            if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
                raise StudioError('Некорректное разрешение.')
            project['resolution_mp'] = value
        if 'aspect_ratio' in payload:
            from .resolution import aspect_pair
            aspect_pair(payload['aspect_ratio'])
            project['aspect_ratio'] = payload['aspect_ratio']
            if project['aspect_ratio'] != original['aspect_ratio']:
                project.pop('motion_exact_aspect', None)
                project['_agent_source_aspect'] = False
        mapping = {s['id']: uid() for s in original['scenes']}
        project['scenes'] = []
        for i, old in enumerate(original['scenes']):
            scene = new_scene(i, old['duration'])
            for key in SCENE_FIELDS | {'media', 'refmods', 'continuous_endpoint', 'duration_custom'}:
                if key in old:
                    scene[key] = copy.deepcopy(old[key])
            scene['id'] = mapping[old['id']]
            if 'steps' in payload:
                scene['steps'] = payload['steps']
            project['scenes'].append(scene)
        def remap(value):
            if isinstance(value, dict):
                for key, child in value.items():
                    if key in ('motion_scene_id', 'reference_scene_id', 'memory_source') and isinstance(child, str) and child in mapping:
                        value[key] = mapping[child]
                    else:
                        remap(child)
            elif isinstance(value, list):
                for child in value:
                    remap(child)
        remap(project)
        store.validate_project(project)
        old_folder = store.project_dir(project_id)
        stage_projects = store.data / 'clone-staging'
        stage_projects.mkdir(parents=True, exist_ok=True)
        staging = stage_projects / project['id']
        staged_store = copy.copy(store)
        staged_store.projects = stage_projects
        staged_service = copy.copy(service)
        staged_service.store = staged_store
        staged_console = copy.copy(console) if console is not None else None
        if staged_console is not None:
            staged_console.service = staged_service
        destination = None
        created = False
        try:
            staging.mkdir()
            created = True
            assets = []
            def collect(value):
                if isinstance(value, dict):
                    if value.get('kind') in ('image', 'video', 'audio') and 'filename' in value:
                        assets.append(value)
                    for child in value.values(): collect(child)
                elif isinstance(value, list):
                    for child in value: collect(child)
            collect(project.get('references', []))
            for scene in project['scenes']: collect(scene.get('media', {}))
            if assets:
                (staging / 'assets').mkdir()
            for asset in assets:
                from .media_inputs import asset_path
                name = asset['filename']
                source = asset_path(store, project_id, asset)
                if not source.is_file() or source.is_symlink():
                    raise StudioError('Назначенный файл проекта недоступен.', 409)
                shutil.copy2(source, contained(staging / 'assets', name))
                input_id = asset.get('input_id')
                asset.pop('input_path', None)
                asset.pop('input_id', None)
                for extra in (asset['id'] + '-preview.jpg',):
                    path = contained(old_folder / 'assets', extra)
                    if path.is_file() and not path.is_symlink(): shutil.copy2(path, contained(staging / 'assets', extra))
                for key in ('url', 'preview_url'):
                    if isinstance(asset.get(key), str):
                        asset[key] = asset[key].replace('/media/' + project_id + '/assets/', '/media/' + project['id'] + '/assets/')
                if str(asset.get('preview_url', '')).startswith('/api/input/'):
                    from .input_library import index
                    thumb = contained(index(store), identifier(input_id) + '.jpg') if input_id else None
                    if thumb and thumb.is_file() and not thumb.is_symlink():
                        local_thumb = asset['id'] + '-preview.jpg'
                        shutil.copy2(thumb, contained(staging / 'assets', local_thumb))
                        asset['preview_url'] = f'/media/{project["id"]}/assets/{local_thumb}'
                    elif asset['kind'] == 'image':
                        asset['preview_url'] = f'/media/{project["id"]}/assets/{name}'
                    else:
                        asset.pop('preview_url', None)
            for asset in assets:
                atomic_json(contained(staging / 'assets', asset['id'] + '.json'), asset)
            from .prompt_state import bind, state as prompt_status
            for i, scene in enumerate(project['scenes']):
                if scene.get('prompt', '').strip() and prompt_status(original, i) == 'ready' and project['aspect_ratio'] == original['aspect_ratio']:
                    bind(project, i, 'manual')
                elif original['scenes'][i].get('prompt_stale') or (scene.get('prompt', '').strip() and project['aspect_ratio'] != original['aspect_ratio']):
                    scene['prompt_stale'] = True
            atomic_json(staging / 'project.json', project)
            authorization = payload.get('authorize')
            if authorization is not None:
                if not isinstance(authorization, dict) or set(authorization) != {'target_seconds', 'user_instruction'}:
                    raise StudioError('Укажите target_seconds и user_instruction.')
                staged_service.approve(project['id'], {'revision': project['revision']})
                project = staged_store.get(project['id'])
                if console is None:
                    raise StudioError('Проверка разрешения недоступна.', 500)
                from .agent_film import authorize
                film = authorize(staged_console, project['id'], {'revision': project['revision'], **authorization})
                project = staged_store.get(project['id'])
                next_action = film['next_action']
            else:
                film = {}
                next_action = {'tool': 'studio_read', 'arguments': {'kind': 'project', 'project_id': project['id'], 'summary': True}}
            review = film.get('generation_review')
            if review:
                review = {**{k:review[k] for k in ('instruction', 'note') if k in review},
                          'scenes': [{k:row[k] for k in ('scene_index','aspect_ratio','resolution_mp','width','height','steps','profile_id','profile_error','model','status') if k in row} for row in review.get('scenes', [])]}
            result = {'project_id': project['id'], 'revision': project['revision'], 'title': project['title'],
                      'scene_count': len(project['scenes']), 'authorized': bool(film), 'authorization_id': film.get('authorization_id'),
                      'resolution_mp': project.get('resolution_mp'), 'aspect_ratio': project['aspect_ratio'], 'scene_steps': [s.get('steps') for s in project['scenes']],
                      'prompt_states': [prompt_status(project, i) for i in range(len(project['scenes']))],
                      'next_action': next_action, 'generation_review': review}
            store.named_projects.mkdir(parents=True, exist_ok=True)
            destination = available_folder(store.named_projects, project['title'])
            if receipt_path:
                atomic_json(receipt_path, {'digest': digest, 'folder': destination.name, 'result': result})
            staging.rename(destination)
            return result
        except Exception:
            if created and staging.exists(): shutil.rmtree(staging)
            raise
