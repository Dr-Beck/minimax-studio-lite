"""Run a motion reference as an ordered chain of ordinary H3 renders and one export."""
from .author_context import request_id
from .storage import StudioError, uid

ACTIVE = {'queued', 'running', 'cancelling'}
OPTIONS = ('prompt', 'steps', 'generation', 'seed', 'seed_mode', 'quality', 'attention',
           'face_refine', 'resolution_mp')


def references(project, index):
    scene_id = project['scenes'][index].get('id')
    return [asset for asset in project.get('references', [])
            if asset.get('kind') == 'video' and (asset.get('video_reference') or {}).get('long_motion') is True
            and asset.get('motion_scene_id') in (None, scene_id) and asset.get('reference_scene_id') in (None, scene_id)]


def previous_seed_history(service, runs, index):
    """Collect actual per-part attempts from prior chains; never touch their media."""
    history = {}
    for row in runs.values():
        if row.get('scene_index') != index:
            continue
        for key, seeds in (row.get('seed_history') or {}).items():
            history.setdefault(str(key), set()).update(seed for seed in seeds if type(seed) is int and 0 <= seed < 2**53)
        child_id = row.get('child_project_id') or (row.get('recipe') or {}).get('project_id')
        if not child_id:
            continue
        try:
            child = service.store.get(child_id)
        except StudioError as exc:
            if exc.status != 404:
                raise
            continue
        for i, scene in enumerate(child.get('scenes', [])):
            seeds = [t.get('seed') for t in scene.get('takes', [])]
            history.setdefault(str(i), set()).update(seed for seed in seeds if type(seed) is int and 0 <= seed < 2**53)
            initial = row.get('initial_seed')
            if seeds and type(initial) is int and 0 <= initial < 2**53:
                history[str(i)].add(initial)
    return {key: sorted(seeds) for key, seeds in history.items() if seeds}


def start(service, pid, payload):
    with service.store.lock:
        project = service.store.get(pid)
        index = payload.get('scene_index', 0)
        if type(index) is not int or not 0 <= index < len(project['scenes']):
            raise StudioError('Выберите сцену для длинного движения.')
        assets = references(project, index)
        asset_id = payload.get('asset_id')
        if not asset_id and assets:
            asset_id = assets[0]['id']
        if not any(asset['id'] == asset_id for asset in assets):
            raise StudioError('Выберите на карточке видео, по которому снять длинное движение.', 409)
        runs = project.setdefault('long_motion_runs', {})
        old = runs.get(asset_id, {})
        last = service.jobs.get(old.get('job_id'), {})
        if last.get('status') in ACTIVE:
            return {'project_id': pid, 'job_id': last['id'], 'status': last['status'], 'revision': project['revision']}
        service.checked(pid, payload)
        if payload.get('resume') is True:
            if not old.get('run_id') or last.get('status', old.get('status')) == 'completed':
                raise StudioError('Для этого видео нет незавершённой длинной генерации.', 409)
            record = old
        else:
            record = {'run_id': uid(), 'asset_id': asset_id, 'scene_index': index,
                      'render_options': {k: payload[k] for k in OPTIONS if k in payload},
                      'initial_seed': payload.get('seed', project['scenes'][index].get('seed')),
                      'seed_history': previous_seed_history(service, runs, index)}
            runs[asset_id] = record
        record.update(status='queued', message='Готовится выбранный отрезок')
        result = service.launch(project, 'long_motion', lambda job: _work(service, job),
                                extra={'long_motion_asset': asset_id, 'long_motion_run': record['run_id']})
        return result


def _change(service, job, **changes):
    with service.store.lock:
        project = service.store.get(job['project_id'])
        row = project['long_motion_runs'][job['long_motion_asset']]
        if row['run_id'] != job['long_motion_run']:
            raise StudioError('Для этого видео начата другая генерация.', 409)
        row.update(changes)
        if changes:
            service.store.save(project, 'long_motion_progress')
            if 'message' in changes:
                job['message'] = changes['message']
                for key in ('part_index', 'total_parts', 'child_project_id'):
                    if key in row:
                        job[key] = row[key]
                from .storage import now
                job['progress_updated_at'] = now()
                service.persist_job(job)
        return dict(row)


def _check(service, job):
    if service.closing.is_set() or service.cancel_events[job['id']].is_set():
        raise StudioError('Длинная генерация остановлена. Готовые части сохранены.', 409)


def _step(service, parent, child, key, launch):
    # A stable request tag makes a submitted child discoverable even if Studio
    # exits between its submission and the next progress update in the source project.
    tag = f"{parent['long_motion_run']}-{key}"
    with service.store.lock:
        _check(service, parent)
        prior = max((row for row in reversed(list(service.jobs.values()))
                     if row.get('agent_request_id') == tag and row.get('project_id') == child),
                    key=lambda row: row.get('created_at', ''), default=None)
        if prior and prior['status'] == 'completed':
            return prior
        if prior and prior['status'] not in ACTIVE and prior.get('preserve_completed_take'):
            scene = service.store.get(child)['scenes'][prior['scene_index']]
            if any(t['id'] == prior.get('take_id') and t['status'] == 'completed' and not t.get('stale')
                   for t in scene['takes']):
                return prior
        if prior and prior['status'] not in ACTIVE and (prior.get('submitted') or prior.get('engine_prompt_completed')
                                                        or service.sample_recovery_available(prior)):
            result = service.reconnect(prior['id'])
            if result.get('status') in ('recovery_available', 'recovery_graph'):
                raise StudioError('Откройте восстановление сохранённого дубля в проекте длинного движения.', 409)
            child_job_id = result['job_id']
        elif prior and prior['status'] in ACTIVE:
            child_job_id = prior['id']
        else:
            token = request_id.set(tag)
            try:
                child_job_id = launch(service.store.get(child)['revision'])['job_id']
            finally:
                request_id.reset(token)
        parent['long_motion_child_job'] = child_job_id
        service.persist_job(parent)
    while True:
        with service.store.lock:
            sub = service.jobs[child_job_id]
            if sub['status'] not in ACTIVE:
                if sub['status'] == 'completed':
                    return sub
                raise StudioError(sub.get('message') or 'Часть не завершена. Можно продолжить.', 409)
        if service.cancel_events[parent['id']].wait(.35) or service.closing.is_set():
            service.cancel(child_job_id)
            _check(service, parent)


def _work(service, job):
    from .long_motion import prepare
    from .job_status import output
    source = job['project_id']
    row = _change(service, job, status='running', message='Подготовка частей движения')
    _check(service, job)
    recipe = row.get('recipe')
    if not recipe:
        recipe = prepare(service, source, {'revision': service.store.get(source)['revision'],
                         'request_id': row['run_id'], 'scene_index': row['scene_index'],
                         'asset_id': row['asset_id'], 'render_options': row['render_options']},
                         cancelled=lambda: service.closing.is_set() or service.cancel_events[job['id']].is_set())
    child = recipe['project_id']
    parts = recipe['parts']
    warnings = list(dict.fromkeys(w for part in parts for w in part.get('reference_warnings', [])))
    job['warnings'] = warnings
    _change(service, job, recipe=recipe, child_project_id=child, total_parts=len(parts), warnings=warnings)
    for part in parts:
        index = part['index']
        _check(service, job)
        _change(service, job, part_index=index, message=f'Часть {index + 1} из {len(parts)}')
        seeds = row.get('seed_history', {}).get(str(index), [])
        if seeds:
            with service.store.lock:
                project = service.store.get(child)
                scene = project['scenes'][index]
                if not scene.get('takes') and not scene.get('_retake_seed_history'):
                    scene['_retake_seed_history'] = seeds
                    service.store.save(project, 'long_motion_retake_seeds')
        sub = _step(service, job, child, f'render-{index}', lambda rev: service.render(child, index, {'revision': rev}))
        project = service.store.get(child)
        scene = project['scenes'][index]
        if scene.pop('_retake_seed_history', None) is not None:
            service.store.save(project, 'long_motion_retake_seeds_consumed')
        tid = sub.get('result_take_id') or sub['take_id']
        take = next((t for t in scene['takes'] if t['id'] == tid), None)
        if not take or take.get('stale') or take.get('status') != 'completed':
            raise StudioError('Дубль части недоступен для продолжения.', 409)
        if scene.get('accepted_take_id') == tid:
            continue
        if scene.get('accepted_take_id'):
            raise StudioError('В проекте длинного движения выбран другой дубль. Проверьте цепочку сцен.', 409)
        if index and (take.get('review_error') or (take.get('config', {}).get('continuity') == 'extender' and not take.get('review'))):
            _step(service, job, child, f'review-{index}',
                  lambda rev: service.review(child, index, {'revision': rev, 'take_id': tid}))
        _check(service, job)
        service.accept(child, index, {'revision': service.store.get(child)['revision'], 'take_id': tid},
                       selection_origin='delegated', authorization_id=row['run_id'])
    _change(service, job, message='Сборка длинного видео')
    export = _step(service, job, child, 'export', lambda rev: service.export(child, {'revision': rev}))
    artifact = output(service, export)
    if not artifact.get('download_url'):
        raise StudioError('Файл сборки отсутствует в проекте длинного движения.', 409)
    with service.store.lock:
        job['long_motion_export_job'] = export['id']
        job['result_project_id'] = child
        _change(service, job, download_url=artifact['download_url'])
        service.finish(job, 'completed', 'Длинное видео готово.')
