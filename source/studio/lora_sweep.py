"""Sequential LoRA comparisons on the ordinary renderer, without a writer."""
import copy
import json
from pathlib import Path

from .storage import StudioError, now, read_json

ACTIVE = {'queued', 'running', 'cancelling'}
FIELDS = 'title loras prompts steps strength resolution_mp duration aspect_ratio seed seed_mode generation_mode keyframe_model generation source_project_id scene_index model turbo_model'.split()


def selected_steps(data, base=None):
    value = data['steps'] if 'steps' in data else (base or {}).get('steps')
    return None if type(value) is int and value == 0 else value


def profile_preview(service, data, *, source=None):
    """Read-only preview using exactly the ordinary scene's model/profile rules."""
    from .generation_options import scene_profile
    from .h3_models import effective_model, selected_model, primary_device
    settings = copy.deepcopy(service.settings.get())
    if source is None and data.get('source_project_id'):
        source = service.store.get(data['source_project_id'])
    source_index = data.get('scene_index', 0)
    if source and (type(source_index) is not int or not 0 <= source_index < len(source['scenes'])):
        raise StudioError('Нет исходной сцены для теста.')
    base = source['scenes'][source_index] if source else {}
    mode = data.get('generation_mode', base.get('generation_mode', 'standard'))
    family = data.get('keyframe_model', base.get('keyframe_model', 'fl2va'))
    if mode not in ('standard', 'keyframes', 'intro', 'outro') or family not in ('fl2va', 'ref2va'):
        raise StudioError('Выберите режим генерации и семейство модели.')
    family = 'fl2va' if mode != 'standard' and family != 'ref2va' and not base.get('refmods') else 'ref2va'
    comfy = service.store.root / settings['comfy_path']
    model = (selected_model(comfy, data['model'], family, studio_root=service.store.root) if data.get('model')
             else effective_model(comfy, settings, family, studio_root=service.store.root))
    if 'turbo_model' in data:
        choice = data['turbo_model']
        if choice is not None and type(choice) is not bool:
            raise StudioError('Турбо-модель: включено, выключено или авто.')
        key = model.replace('\\', '/').casefold()
        if choice is None:
            settings['h3_turbo_models'].pop(key, None)
        else:
            settings['h3_turbo_models'][key] = choice
    if not isinstance(data.get('generation', {}), dict):
        raise StudioError('Некорректные настройки генерации.')
    scene = {'generation_mode': mode, 'keyframe_model': family,
             'generation': {**base.get('generation', {}), **data.get('generation', {})},
             'refmods': copy.deepcopy(base.get('refmods', []))}
    if 'steps' in data or base.get('steps') is not None:
        scene['steps'] = selected_steps(data, base)
    profile = scene_profile(scene, model=model, settings=settings)
    return {'model': model, 'family': family, 'profile': profile,
            'turbo_model': bool(profile.get('accelerated_steps')),
            'turbo_override': profile.get('turbo_override'), 'device': primary_device(settings)}


def start(service, data):
    if set(data) - set(FIELDS):
        raise StudioError('Неизвестные настройки LoRA-теста: ' + ', '.join(sorted(set(data) - set(FIELDS))))
    loras, prompts = data.get('loras'), data.get('prompts')
    if not isinstance(loras, list) or not loras or not all(isinstance(n, str) and n for n in loras):
        raise StudioError('Выберите хотя бы одну LoRA.')
    if len(set(loras)) != len(loras):
        raise StudioError('Одна LoRA выбрана дважды.')
    if not isinstance(prompts, list) or not prompts:
        raise StudioError('Добавьте хотя бы один тест-промпт.')
    normalized = []
    for prompt in prompts:
        row = {'prompt': prompt} if isinstance(prompt, str) else prompt
        if not isinstance(row, dict) or set(row) - {'prompt', 'label', 'source_project_id', 'scene_index', 'generation_mode', 'keyframe_model', 'materials'} or not isinstance(row.get('prompt'), str) or not row['prompt'].strip():
            raise StudioError('Каждый тест содержит prompt и необязательные label/source_project_id/scene_index/generation_mode/keyframe_model.')
        normalized.append(copy.deepcopy(row))
    from .model_paths import resolve_model
    from .generation_options import validate_options
    settings = service.settings.get()
    for name in loras:
        validate_options({'steps': selected_steps(data), 'generation': {'extra_lora': name, 'extra_lora_strength': data.get('strength', 1)}})
        if not resolve_model(service.store.root / settings['comfy_path'], 'loras', name, studio_root=service.store.root):
            raise StudioError('LoRA не найдена: ' + name, 404)
    with service.store.lock:
        for row in normalized:
            pid = row.get('source_project_id', data.get('source_project_id'))
            if pid:
                source = service.store.get(pid)
                if row.get('materials'):
                    material=row['materials']
                    source.update(references=copy.deepcopy(material.get('references',[])),notes=material.get('notes',''))
                    source['scenes'][row.get('scene_index',0)].update(media=copy.deepcopy(material.get('media',{})),refmods=copy.deepcopy(material.get('refmods',[])))
                row['source_snapshot'] = source
        if data.get('model') or 'turbo_model' in data:
            # Resolve every source's actual native family before changing any
            # setting. A shared compatible model is selected for both families;
            # RefMods make their scene Ref2VA just as in ordinary generation.
            update, overrides = {}, dict(service.settings.get()['h3_turbo_models'])
            for row in normalized:
                options = dict(data)
                options.update({key: row[key] for key in ('generation_mode', 'keyframe_model', 'scene_index', 'source_project_id') if key in row})
                resolved = profile_preview(service, options, source=row.get('source_snapshot'))
                update['h3_' + resolved['family'] + '_model'] = resolved['model']
                if 'turbo_model' in data:
                    key = resolved['model'].replace('\\', '/').casefold()
                    if data['turbo_model'] is None:
                        overrides.pop(key, None)
                    else:
                        overrides[key] = data['turbo_model']
            if 'turbo_model' in data:
                update['h3_turbo_models'] = overrides
            service.settings.update(update)
        parent = service.store.create({'title': data.get('title') or 'LoRA · сравнение', 'scene_count': 1,
                                       'scene_duration': data.get('duration', 3), 'aspect_ratio': data.get('aspect_ratio', '16:9'),
                                       'resolution_mp': data.get('resolution_mp', .3)})
        parent['workspace'] = 'lora_sweep'
        service.store.save(parent, 'sweep_created')
        rows = [{'lora': name, 'prompt_index': i, 'label': prompt.get('label') or f'Промпт {i+1}',
                 'status': 'pending', 'decision': None} for name in loras for i, prompt in enumerate(normalized)]
        return service.launch(parent, 'sweep', lambda job: run(service, job), extra={
            'external_author': True, 'sweep': {'config': copy.deepcopy(data), 'prompts': normalized, 'items': rows},
            'stage': 'Подготовка пакетного теста', 'progress': 0, 'progress_scope': 'batch'})


def clone_project(service, job, row):
    from .media_inputs import asset_path, import_asset
    from .input_library import InputAsset, attach, publish
    store = service.store
    config = job['sweep']['config']
    variant = job['sweep']['prompts'][row['prompt_index']]
    source = variant.get('source_snapshot')
    source_index = variant.get('scene_index', config.get('scene_index', 0))
    if source and (type(source_index) is not int or not 0 <= source_index < len(source['scenes'])):
        raise StudioError('Нет исходной сцены для теста.')
    base = source['scenes'][source_index] if source else {}
    project = store.create({'title': Path(row['lora']).stem + ' · ' + row['label'], 'idea': variant['prompt'], 'scene_count': 1,
        'scene_duration': config.get('duration', base.get('duration', 3)),
        'aspect_ratio': config.get('aspect_ratio', (source or {}).get('aspect_ratio', '16:9')),
        'resolution_mp': config.get('resolution_mp', (source or {}).get('resolution_mp', .3))})
    project['sweep_id'] = job['id']
    scene = project['scenes'][0]
    generation = copy.deepcopy(base.get('generation', {}))
    generation.update(config.get('generation', {}))
    generation.pop('extra_loras', None)
    generation.update(extra_lora=row['lora'], extra_lora_strength=config.get('strength', 1))
    scene.update(generation=generation, steps=selected_steps(config, base),
                 seed=config.get('seed', 42), seed_mode=config.get('seed_mode', 'fixed'),
                 generation_mode=variant.get('generation_mode', config.get('generation_mode', base.get('generation_mode', 'standard'))),
                 keyframe_model=variant.get('keyframe_model', config.get('keyframe_model', base.get('keyframe_model', 'fl2va'))),
                 refmods=copy.deepcopy(base.get('refmods', [])), description=variant['prompt'], continuity='none', face_refine=False)
    project['plan'] = variant['prompt']
    project['plan_approved'] = True
    project['notes'] = (source or {}).get('notes', '')
    remapped_ids = {}
    def clone(asset, purpose, *, assigned=True):
        original = copy.deepcopy(asset)
        path = asset_path(store, source['id'], original)
        publish(store, original, path)
        from .resolution import matches_aspect
        prepare_endpoint = assigned and purpose in ('first_frame', 'last_frame') and (
            not matches_aspect(original['width'], original['height'], project['aspect_ratio']) or
            original.get('crop') and original['crop'].get('aspect_ratio') != project['aspect_ratio'])
        if prepare_endpoint:
            from .frame_geometry import prepare_frame
            # Remove automatic old padding; preserve an explicitly chosen crop.
            # The original remains immutable and linked in the new receipt.
            endpoint = original.get('original', original) if original.get('frame_geometry', {}).get('fit') == 'pad' else original
            endpoint_path = asset_path(store, source['id'], endpoint)
            pixels, _, geometry = prepare_frame(store.root, endpoint_path.read_bytes(), endpoint['name'], project['aspect_ratio'], 'pad')
            result = import_asset(store, project, pixels, Path(original['name']).stem + '-frame.png', purpose)
            result['frame_geometry'] = geometry
        else:
            result = attach(store, project, InputAsset(store, original['input_id']), purpose)
        for field in ('video_reference', 'reference_role', 'description', 'frame_geometry', 'crop', 'audio_role', 'speaker_asset_id'):
            if prepare_endpoint and field in ('frame_geometry', 'crop'):
                continue
            if field in original:
                result[field] = copy.deepcopy(original[field])
        if original.get('original') or prepare_endpoint:
            retained = original.get('original', original)
            result['original'] = clone(retained, 'first_frame' if retained['kind'] == 'image' else 'source_video', assigned=False)
        if assigned:
            remapped_ids[original['id']] = result['id']
        from .storage import atomic_json
        atomic_json(store.project_dir(project['id']) / 'assets' / (result['id'] + '.json'), result)
        return result
    if source:
        for asset in source.get('references', []):
            project['references'].append(clone(asset, 'reference'))
        scene['media'] = {role: clone(asset, role) for role, asset in base.get('media', {}).items() if asset}
        for old, new in remapped_ids.items():
            project['notes'] = project['notes'].replace('"' + old + '"', '"' + new + '"')
        for asset in [*project['references'], *scene['media'].values()]:
            if asset.get('speaker_asset_id'):
                old = asset['speaker_asset_id']
                if old not in remapped_ids:
                    raise StudioError('Голос потерял связь с фотографией героя в исходном тесте.', 409)
                asset['speaker_asset_id'] = remapped_ids[old]
                from .storage import atomic_json
                atomic_json(store.project_dir(project['id']) / 'assets' / (asset['id'] + '.json'), asset)
    store.validate_project(project)
    store.save(project, 'sweep_inputs')
    from .agent_console import AgentConsole
    console = AgentConsole(service)
    inputs = console.inputs(project['id'])
    scene['prompt'] = template_prompt(variant['prompt'], inputs)
    from .prompt_state import bind
    bind(project, 0, 'external_sweep')
    store.save(project, 'sweep_prompt')
    return project


def template_prompt(text, inputs):
    """Keep full H3 text verbatim; plain descriptions get only structural fields."""
    from .h3_prompt import FIELD_RE
    if FIELD_RE.search(text):
        return text
    labels = inputs.get('labels', [])
    role_text = '\n'.join(f"<Subject {i+1}> uses <{a['label']}>: {a.get('description') or a.get('role') or 'reference for the described subject'}." for i, a in enumerate(labels))
    anchors = inputs.get('ref_keyframe_anchors') or ''
    shot = text if text.lstrip().startswith('[Shot 1]') else '[Shot 1] ' + text
    if inputs['h3_mode'] == 'ref2va':
        task = 'keyframe completion + reference generation' if anchors else 'reference generation'
        if inputs.get('source_video'):task = 'video continuation + ' + task
        if inputs.get('audio_count'):task += ' + audio reference'
        return (f'subject_definitions: {anchors}\n{role_text}\n\nsummary: [{task}] Referenced subjects.\n\n'
                f'retention_analysis: Preserve the assigned identities and roles. {role_text}\n\n'
                f'detailed_description: {anchors}\n{shot}\n\noverall_soundscape: Natural scene ambience.\n\nnon_diegetic_music: N/A')
    prefix = inputs.get('alignment_prefix_shot1') or ''
    return ((prefix + '\n\n' if prefix else '') + f'integrated_multimodal_description: {shot}\n\n'
            'overall_soundscape: Natural scene ambience.\n\nnon_diegetic_music: N/A')


def run(service, job):
    from .director_context import current
    from .author_context import external_author
    from .agent_console import AgentConsole
    token, author = current.set(job['id']), external_author.set(True)
    cancel = service.cancel_events[job['id']]
    try:
        rows = job['sweep']['items']
        for number, row in enumerate(rows):
            if cancel.is_set() or service.closing.is_set():
                break
            try:
                with service.store.lock:
                    row['status'] = 'preparing'
                    job.update(stage=f"{number+1}/{len(rows)} · {row['lora']} · {row['label']}", progress=number/len(rows), progress_updated_at=now())
                    service.persist_job(job)
                    project = clone_project(service, job, row)
                    row['project_id'] = project['id']
                    console = AgentConsole(service)
                    prepared = console.prepare(project['id'], {'revision': project['revision']})
                    result = console.dispatch('run', project['id'], {'prepared_id': prepared['prepared_id']})
                    child = service.jobs[result['job_id']]
                    child.update(sweep_id=job['id'], sweep_index=number)
                    launched = service.store.get(project['id'])['scenes'][0]
                    row.update(job_id=child['id'], status='running', seed=launched['seed'], prompt=launched['prompt'], effective_config=copy.deepcopy(launched['takes'][-1]['config']))
                    service.persist_job(child)
                    service.persist_job(job)
                while child['status'] in ACTIVE and not service.closing.is_set():
                    if cancel.is_set() and child['status'] != 'cancelling':
                        service.cancel(child['id'])
                    # Wait on pushed worker state, not a network poll.
                    service.events.read(service.events.sequence, timeout=.5)
                with service.store.lock:
                    from .job_status import output
                    row.update(status=child['status'], message=child.get('message', ''), **output(service, child))
                    actual = service.store.get(child['project_id'])['scenes'][0]['takes'][-1]
                    row.update(seed=actual['seed'], effective_config=copy.deepcopy(actual['config']))
                    service.persist_job(job)
                if child['status'] == 'interrupted' and child.get('submitted'):
                    service.finish(job, 'interrupted', 'Исход задания движка неизвестен. Очередь приостановлена; проверьте ' + child['id'])
                    return
            except StudioError as exc:
                row.update(status='failed', message=str(exc), error_details=exc.details)
                service.persist_job(job)
                # A bad matrix cell does not throw away the rest of an explicit batch.
        with service.store.lock:
            for row in rows:
                if row['status'] == 'pending' and (cancel.is_set() or service.closing.is_set()):
                    row['status'] = 'cancelled'
            complete = sum(r['status'] == 'completed' for r in rows)
            service.finish(job, 'cancelled' if cancel.is_set() or service.closing.is_set() else 'completed',
                           f'LoRA-тест: готово {complete}/{len(rows)}. Результаты доступны в галерее.')
    finally:
        current.reset(token)
        external_author.reset(author)


def view(service, job_id=None):
    from .job_status import view as job_view
    jobs = [j for j in service.jobs.values() if j.get('kind') == 'sweep' and (not job_id or j['id'] == job_id)]
    return {'schema': 'studio.sweep.v1', 'sweeps': [{**job_view(service, j), 'config': j['sweep']['config'],
             'items': copy.deepcopy(j['sweep']['items'])} for j in reversed(jobs)]}


def decide(service, data):
    with service.store.lock:
        job = service.jobs.get(data.get('job_id'))
        if not job or job.get('kind') != 'sweep' or type(data.get('index')) is not int or not 0 <= data['index'] < len(job['sweep']['items']) or 'decision' not in data or data['decision'] not in ('keep', 'discard', None):
            raise StudioError('Выберите результат и отметку оставить/отсеять.')
        job['sweep']['items'][data['index']]['decision'] = data['decision']
        service.persist_job(job)
    return view(service, job['id'])


def route(handler, path, method):
    if not path.startswith('/api/lora-sweeps'):
        return False
    if path == '/api/lora-sweeps/presets':
        from .lora_presets import read, save
        if method == 'GET':handler.send_json(read(handler.service)); return True
        if method == 'POST':handler.send_json(save(handler.service, handler.json_body())); return True
    if method == 'GET' and path == '/api/lora-sweeps':
        handler.send_json(view(handler.service)); return True
    if method == 'POST' and path == '/api/lora-sweeps/profile':
        handler.send_json(profile_preview(handler.service, handler.json_body())); return True
    if method == 'POST' and path == '/api/lora-sweeps':
        handler.send_json(start(handler.service, handler.json_body()), 202); return True
    if method == 'POST' and path == '/api/lora-sweeps/decision':
        handler.send_json(decide(handler.service, handler.json_body())); return True
    return False
