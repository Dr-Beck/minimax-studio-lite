"""Read and reuse a saved take without invoking a writer or restoring its old GPU."""
import copy

from .storage import SCENE_FIELDS, StudioError, identifier, read_json


def snapshot(project):
    result = copy.deepcopy({key: project[key] for key in
        ('plan', 'story_bible', 'notes', 'references', 'refmod_cast', 'aspect_ratio', 'resolution_mp', 'audio', 'clip_editor') if key in project})
    if 'clip_editor' in result:result['clip_editor'].pop('selection_cache', None)
    return result


def read(service, pid, tid):
    project = service.store.get(pid)
    scene = next((s for s in project['scenes'] if any(t['id'] == tid for t in s['takes'])), None)
    if scene is None:
        raise StudioError('Дубль не найден.', 404)
    take = next(t for t in scene['takes'] if t['id'] == tid)
    request = read_json(service.store.project_dir(pid) / 'takes' / identifier(tid) / 'request.json', {})
    saved = request.get('scene', {})
    config = request.get('config') or take.get('config', {})
    spec = config.get('render_spec', {})
    profile = spec.get('generation_profile', {})
    context = request.get('project_snapshot', {})
    inputs = spec.get('input_contract', {})
    media = saved.get('media', {})
    operation = saved.get('generation_mode', config.get('generation_mode', 'standard'))
    labels = spec.get('references', inputs.get('labels', []))
    mode = ('Первый + последний кадр' if media.get('first_frame') and media.get('last_frame') else
            'С первого кадра' if media.get('first_frame') else 'С последнего кадра' if media.get('last_frame') else
            'Начало к видео' if operation == 'intro' else 'Продолжение видео' if operation == 'outro' else
            f'Мультиреференс · {len(labels)}' if labels else 'Текст → видео')
    megapixels = context.get('resolution_mp') or config.get('width', 0) * config.get('height', 0) / 1e6 or project.get('resolution_mp', .6)
    return {'project_id': pid, 'take_id': tid, 'scene_index': scene['index'],
            'prompt': saved.get('prompt', take.get('prompt', spec.get('source_prompt', spec.get('prompt', '')))),
            'h3_prompt': spec.get('prompt'), 'user_request': copy.deepcopy(saved.get('user_request')),
            'edit_feedback': request.get('edit_feedback'), 'actual_parent_take_id': config.get('boundary_parent_take_id') or config.get('previous_take_id'),
            'scenario': context.get('plan', saved.get('description', '')),
            'scene_description': saved.get('description'),
            'scenario_source': 'saved' if context.get('plan') else 'scene',
            'scene': copy.deepcopy(saved), 'project_snapshot': copy.deepcopy(context), 'edit_snapshot': request.get('edit_snapshot'),
            'profile': copy.deepcopy(profile), 'config': copy.deepcopy(config),
            'seed': saved.get('seed', take.get('seed')), 'references': copy.deepcopy(labels), 'input_contract': copy.deepcopy(inputs),
            'mode': mode, 'h3_mode': inputs.get('h3_mode'), 'duration': saved.get('duration'),
            'resolution_mp': megapixels}


def render_snapshot(service, project, index, tid):
    """Build a one-render copy of a complete modern receipt; do not edit the project."""
    recipe = read(service, project['id'], tid)
    scene = project['scenes'][index]
    take = next((item for item in scene['takes'] if item['id'] == tid), None)
    saved, context, profile = recipe['scene'], recipe['project_snapshot'], recipe['profile']
    if (project.get('workspace') == 'clip_edit' or recipe['config'].get('edit_source')
            or recipe['scene_index'] != index or not take or take.get('status') != 'completed'
            or not saved or 'references' not in context or not {'model', 'encoder', 'video_vae'} <= profile.keys()):
        raise StudioError('У этого дубля нет полного сохранённого рецепта для повтора.', 409)
    parent = recipe['actual_parent_take_id']
    if parent and (not index or project['scenes'][index - 1].get('accepted_take_id') != parent):
        raise StudioError('Исходная сцена старого дубля больше не выбрана.', 409)
    result = copy.deepcopy(project)
    target = result['scenes'][index]
    for key in ('_replay_parent_take_id', '_replay_edit', '_replay_geometry', '_replay_profile', 'scene_memory'):
        target.pop(key, None)
    for key in SCENE_FIELDS | {'media', 'refmods'}:
        if key in saved:
            target[key] = copy.deepcopy(saved[key])
        elif key in ('media', 'refmods'):
            target.pop(key, None)
    if recipe['user_request'] is not None: target['user_request'] = copy.deepcopy(recipe['user_request'])
    else: target.pop('user_request', None)
    target.update(prompt=recipe['prompt'], seed=recipe['seed'], seed_mode='fixed',
                  _replay_profile=copy.deepcopy(profile))
    extras = profile.get('extra_loras')
    if extras is None:extras = [profile['extra_lora']] if profile.get('extra_lora') else []
    target.setdefault('generation', {})['extra_loras'] = copy.deepcopy(extras)
    if 'scene_memory' in saved:
        target['scene_memory'] = copy.deepcopy(saved['scene_memory'])
    result.pop('refmod_cast', None)
    for key in ('plan', 'story_bible', 'notes', 'references', 'refmod_cast', 'aspect_ratio', 'resolution_mp'):
        if key in context:
            result[key] = copy.deepcopy(context[key])
    if 'resolution_mp' not in context:
        result['resolution_mp'] = recipe['resolution_mp']
    if 'aspect_ratio' not in context and recipe['config'].get('width') and recipe['config'].get('height'):
        from math import gcd
        width, height = recipe['config']['width'], recipe['config']['height']
        divisor = gcd(width, height)
        result['aspect_ratio'] = f'{width//divisor}:{height//divisor}'
    target['_replay_geometry'] = {'resolution_mp': result.get('resolution_mp'),
        'aspect_ratio': result.get('aspect_ratio'), 'width': recipe['config'].get('width'),
        'height': recipe['config'].get('height')}
    from .media_inputs import asset_path
    assets = [*result.get('references', []), *(a for a in target.get('media', {}).values() if a)]
    if any(not asset_path(service.store, project['id'], asset).is_file() for asset in assets):
        raise StudioError('Файл старого рецепта недоступен; выберите другой дубль.', 409)
    return result


def parent_profile_snapshot(service, project, index, tid):
    """Use the accepted parent's generation profile for one new scene only."""
    if project.get('workspace') == 'clip_edit' or index < 1 or project['scenes'][index - 1].get('accepted_take_id') != tid:
        raise StudioError('Принятый исходный дубль изменился.', 409)
    recipe = read(service, project['id'], tid)
    parent = project['scenes'][index - 1]
    take = next((row for row in parent['takes'] if row['id'] == tid), None)
    profile, saved = recipe['profile'], recipe['scene']
    if (recipe['scene_index'] != index - 1 or not take or take.get('status') != 'completed'
            or take.get('stale') or not saved or not {'model', 'encoder', 'video_vae', 'audio_vae'} <= profile.keys()):
        raise StudioError('Полный профиль исходного дубля недоступен.', 409)
    settings = service.settings.get()
    from .model_paths import resolve_model
    comfy = service.store.root / settings.get('comfy_path', 'engine')
    def exact_model(category, name):
        found = resolve_model(comfy, category, name, studio_root=service.store.root)
        return found and found[0].replace('\\', '/').casefold() == str(name).replace('\\', '/').casefold()
    for key, category in (('model', 'diffusion_models'), ('encoder', 'text_encoders'),
                          ('video_vae', 'vae'), ('audio_vae', 'vae'), ('lora', 'loras'),
                          ('latent_upscaler', 'latent_upscale_models')):
        if profile.get(key) and not exact_model(category, profile[key]):
            raise StudioError('Для прежнего профиля не найден файл: ' + profile[key], 409)
    extras = profile.get('extra_loras')
    if extras is None:extras = [profile['extra_lora']] if profile.get('extra_lora') else []
    for extra in extras:
        if not exact_model('loras', extra['name']):
            raise StudioError('Для прежнего профиля не найден файл: ' + extra['name'], 409)
    result = copy.deepcopy(project)
    scene = result['scenes'][index]
    for key in ('_replay_parent_take_id', '_replay_edit', '_replay_geometry'):
        scene.pop(key, None)
    for key in ('generation', 'steps', 'attention'):
        if key in saved:
            scene[key] = copy.deepcopy(saved[key])
        else:
            scene.pop(key, None)
    scene['_replay_profile'] = copy.deepcopy(profile)
    scene.setdefault('generation', {})['extra_loras'] = copy.deepcopy(extras)
    return result


def validate_parent_profile(project, index, config):
    """Do not offer a parent profile if graph construction changed its recipe."""
    saved = project['scenes'][index]['_replay_profile']
    actual = config['render_spec']['generation_profile']
    names = {'model', 'encoder', 'video_vae', 'audio_vae', 'lora', 'latent_upscaler'}
    keys = (*names, 'pipeline', 'steps', 'sampler', 'scheduler', 'lora_strength',
            'attention', 'shift_video', 'shift_audio', 'denoise', 'deno_memory', 'split_step', 'sol_tau',
            'fp16_accumulation', 'scheduler_model', 'turbo_override', 'accelerated_steps', 'author_preset')
    for key in keys:
        old = saved.get(key, 'standard' if key == 'pipeline' else None)
        new = actual.get(key, 'standard' if key == 'pipeline' else None)
        if key in names:
            old = str(old or '').replace('\\', '/').casefold()
            new = str(new or '').replace('\\', '/').casefold()
        if old != new:
            raise StudioError('Прежний профиль не удалось воспроизвести: изменился параметр ' + key + '.', 409)
    def extras(profile):
        values = profile.get('extra_loras')
        if values is None:values = [profile['extra_lora']] if profile.get('extra_lora') else []
        return [(str(row['name']).replace('\\', '/').casefold(), float(row['strength'])) for row in values]
    if extras(saved) != extras(actual):
        raise StudioError('Прежний профиль не удалось воспроизвести: изменились дополнительные LoRA.', 409)


def restore(service, pid, tid, payload):
    with service.store.lock:
        project = service.checked(pid, payload)
        recipe = read(service, pid, tid)
        editor_before = copy.deepcopy(project.get('clip_editor'))
        scene = project['scenes'][recipe['scene_index']]
        saved = recipe['scene']
        for key in SCENE_FIELDS | {'media', 'refmods'}:
            if key in saved:
                scene[key] = copy.deepcopy(saved[key])
        if recipe['user_request'] is not None: scene['user_request'] = copy.deepcopy(recipe['user_request'])
        else: scene.pop('user_request', None)
        scene.update(prompt=recipe['prompt'], seed=recipe['seed'], seed_mode='fixed')
        if recipe['profile']:
            scene['_replay_profile'] = copy.deepcopy(recipe['profile'])
            scene['steps'] = recipe['profile']['steps']
            extras=recipe['profile'].get('extra_loras')
            if extras is None:extras=[recipe['profile']['extra_lora']] if recipe['profile'].get('extra_lora') else []
            scene.setdefault('generation', {})['extra_loras'] = copy.deepcopy(extras)
        for key, value in recipe['project_snapshot'].items():
            project[key] = copy.deepcopy(value)
        # Old receipts still contain the scene and asset IDs. Resolve the saved
        # reference order from their immutable asset receipts, never today's order.
        if 'references' not in recipe['project_snapshot'] and (recipe['input_contract'] or recipe['references']):
            assets = []
            endpoint_ids = {a['id'] for a in saved.get('media', {}).values() if a}
            frozen = {a['id']: a for key in ('pictures', 'videos', 'audios') for a in recipe['input_contract'].get(key, [])}
            seen = set(endpoint_ids)
            for row in recipe['references']:
                aid = row.get('asset_id') or row.get('id')
                if aid and aid not in seen and row.get('role') not in ('refmod', 'scene_memory'):
                    asset = frozen.get(aid) or read_json(service.store.project_dir(pid) / 'assets' / (identifier(aid) + '.json'))
                    if asset:
                        assets.append(asset)
                        seen.add(aid)
            project['references'] = assets
            # Saved role descriptions override unrelated roles from today's form.
            if assets:
                import json
                notes = project.get('notes', '')
                start, end = '\n[Роли файлов Studio]\n', '\n[/Роли файлов Studio]'
                left, right = notes.find(start), notes.find(end)
                if left >= 0 and right >= left:notes = notes[:left] + notes[right + len(end):]
                roles = {a['id']: {'file': a.get('name', ''), 'description': a.get('description', a.get('name', ''))} for a in assets}
                project['notes'] = notes + start + json.dumps(roles, ensure_ascii=False) + end
        if 'aspect_ratio' not in recipe['project_snapshot'] and recipe['config'].get('width') and recipe['config'].get('height'):
            from math import gcd
            width, height = recipe['config']['width'], recipe['config']['height']
            divisor = gcd(width, height)
            project['aspect_ratio'] = f'{width//divisor}:{height//divisor}'
        if recipe['resolution_mp']:
            project['resolution_mp'] = recipe['resolution_mp']
        scene['_replay_geometry'] = {'resolution_mp': project['resolution_mp'], 'aspect_ratio': project['aspect_ratio'],
                                    'width': recipe['config'].get('width'), 'height': recipe['config'].get('height')}
        scene['_replay_parent_take_id'] = recipe['config'].get('previous_take_id')
        scene.pop('_replay_edit', None)
        if recipe['config'].get('edit_source'):
            from .take_replay_edit import restore_edit
            restore_edit(service, project, scene, recipe)
            if editor_before and editor_before.get('messages') != project['clip_editor'].get('messages'):
                from .storage import now
                project['clip_editor'].setdefault('discussions', []).append({'at':now(), 'messages':editor_before.get('messages',[]), 'agreement':editor_before.get('agreement')})
        scene['status'] = 'accepted' if scene.get('accepted_take_id') else 'ready'
        project['plan_approved'] = True
        from .prompt_state import bind
        bind(project, scene['index'], 'repeat_take')
        service.store.validate_project(project)
        service.store.save(project, 'restore_take_recipe')
        return service.project(pid)
