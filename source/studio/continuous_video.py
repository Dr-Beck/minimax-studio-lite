"""One-button continuous film built on Studio's existing writer/render/export jobs."""
import copy
import json
import shutil

from .duration_plan import split_total
from .storage import StudioError, new_scene
from .director_context import busy, current
from .auto_director import Director

CONTROLS = ('quality', 'steps', 'generation', 'attention', 'seed', 'seed_mode',
            'face_refine', 'refmods', 'keyframe_model')


def _rebind_references(project, old_id, new_id):
    for asset in project.get('references', []):
        if asset.get('motion_scene_id') == old_id:
            asset['motion_scene_id'] = new_id
        if asset.get('reference_scene_id') == old_id:
            asset['reference_scene_id'] = new_id


def _branch(service, source):
    """Keep a filmed project and its accepted takes intact when making a new plan."""
    fields = ('idea', 'notes', 'story_bible', 'aspect_ratio', 'resolution_mp', 'output_processing')
    values = {k: copy.deepcopy(source[k]) for k in fields if k in source}
    values.update(title=source['title'][:105] + ' · новое видео', scene_count=1, scene_duration=10)
    target = service.store.create(values)
    src = service.store.project_dir(source['id']) / 'assets'
    dst = service.store.project_dir(target['id']) / 'assets'
    if src.exists():
        shutil.copytree(src, dst, dirs_exist_ok=True)
    def remap(value):
        return json.loads(json.dumps(value, ensure_ascii=False).replace('/media/' + source['id'] + '/', '/media/' + target['id'] + '/'))
    target['references'] = remap(source.get('references', []))
    target['reference_workspace'] = source.get('reference_workspace', bool(target['references']))
    _rebind_references(target, source['scenes'][0]['id'], target['scenes'][0]['id'])
    for key in ('generation_mode', 'media', *CONTROLS):
        if key in source['scenes'][0]: target['scenes'][0][key] = remap(source['scenes'][0][key])
    if source.get('continuous_video') and len(source['scenes']) > 1:
        last = source['scenes'][-1].get('media', {}).get('last_frame')
        if last:
            target['scenes'][0].setdefault('media', {})['last_frame'] = remap(last)
            target['scenes'][0]['generation_mode'] = 'keyframes'
    target['_continuous_source_plan'] = source.get('plan', '')
    target['_continuous_prepared'] = True
    return service.store.save(target, 'continuous_branch')


def _configure(project, timing):
    """Move first/last inputs to the endpoints and copy the user's controls."""
    template = copy.deepcopy(project['scenes'][0])
    media = template.get('media', {}) if template.get('generation_mode') == 'keyframes' else {}
    first, last = media.get('first_frame'), media.get('last_frame')
    scenes = []
    for index, duration in enumerate(timing['durations']):
        scene = new_scene(index, duration)
        for key in CONTROLS:
            if key in template: scene[key] = copy.deepcopy(template[key])
        scene.update(duration_custom=True, continuity='none' if index == 0 else 'extender', context_frames=22)
        endpoints = {}
        if index == 0 and first: endpoints['first_frame'] = copy.deepcopy(first)
        if index == len(timing['durations']) - 1 and last: endpoints['last_frame'] = copy.deepcopy(last)
        scene['media'] = endpoints
        scene['generation_mode'] = 'keyframes' if endpoints else 'standard'
        if index and last and index == len(timing['durations']) - 1: scene['continuous_endpoint'] = True
        elif index: scene['continuous_boundary_reference'] = True
        scenes.append(scene)
    _rebind_references(project, template['id'], scenes[0]['id'])
    project.update(scenes=scenes, scene_count=len(scenes), scene_duration=scenes[0]['duration'],
                   duration_mode='total', total_duration=timing['seconds'], plan='', plan_approved=False)
    return project


def _needs_branch(project):
    first = project['scenes'][0]
    active_slots = {'first_frame','last_frame'} if first.get('generation_mode') == 'keyframes' else set()
    hidden_media = any(asset for slot,asset in first.get('media',{}).items() if slot not in active_slots)
    return bool(any(s.get('takes') for s in project['scenes']) or project.get('exports') or
                (not project.get('_continuous_prepared') and (
                    hidden_media or
                    project.get('plan', '').strip() or
                    any(s.get('media') for s in project['scenes'][1:]) or
                    any(s.get('description', '').strip() or s.get('prompt', '').strip() for s in project['scenes']))))


def _source(service, project_id, payload):
    project = service.checked(project_id, payload)
    if project.get('workspace', 'video') != 'video' or not project.get('scenes'):
        raise StudioError('Откройте проект на вкладке «Видео». Материалы текущего проекта сохранены.', 409)
    if busy(project):
        raise StudioError('Проект уже выполняет задание.', 409)
    return project


def branch(service, project_id, payload):
    """Prepare a safe destination before the UI saves draft fields or uploads."""
    with service.store.lock:
        project = _source(service, project_id, payload)
        if _needs_branch(project): project = _branch(service, project)
        return {'project_id': project['id'], 'revision': project['revision']}


def _plan_identity(project):
    project_keys = ('idea', 'plan', 'story_bible', 'notes', 'references', 'aspect_ratio', 'resolution_mp', 'output_processing')
    scene_keys = ('id', 'title', 'description', 'control_card', 'duration', 'continuity', 'context_frames',
                  'generation_mode', 'keyframe_model', 'media', 'quality', 'steps', 'generation', 'attention',
                  'seed_mode', 'face_refine', 'refmods', 'continuous_endpoint')
    state = project.get('continuous_video') or {}
    return {**{k: copy.deepcopy(project.get(k)) for k in project_keys},
            **({'context_method': state['context_method']} if 'context_method' in state else {}),
            'scenes': [{**{k: copy.deepcopy(scene.get(k)) for k in scene_keys},
                        **({'continuous_boundary_reference': scene['continuous_boundary_reference']} if 'continuous_boundary_reference' in scene else {}),
                        **({'seed': scene.get('seed')} if scene.get('seed_mode', 'fixed') == 'fixed' else {})}
                       for scene in project['scenes']]}


def _parents(service, job_id, pid):
    """Follow only explicit retries in this project, including repeated interruptions."""
    ids = set()
    while job_id and job_id not in ids:
        job = service.jobs.get(job_id, {})
        if job.get('project_id') != pid or job.get('kind') != 'continuous_video':
            break
        ids.add(job_id)
        job_id = job.get('previous_job_id')
    return ids


def start(service, project_id, payload):
    if set(payload) - {'revision', 'total_duration', 'resume', 'context_method'}:
        raise StudioError('Неизвестный параметр непрерывного видео.')
    if 'context_method' in payload and payload['context_method'] not in ('pin', 'guides'):
        raise StudioError('Метод продолжения должен быть pin или guides.')
    if 'resume' in payload and type(payload['resume']) is not bool:
        raise StudioError('Параметр resume должен быть true или false.')
    timing = split_total(payload.get('total_duration'))
    with service.store.lock:
        project = _source(service, project_id, payload)
        if not project.get('idea', '').strip(): raise StudioError('Напишите идею видео.')
        state = project.get('continuous_video')
        resume = payload.get('resume') is True
        if resume:
            if not isinstance(state, dict) or state.get('total_duration') != timing['seconds']:
                raise StudioError('Сохранённый план другой длительности. Начните новое видео.', 409)
            if 'context_method' in payload and payload['context_method'] != state.get('context_method', 'guides'):
                raise StudioError('Для повтора используйте исходный метод продолжения или начните новое видео.', 409)
            if state.get('plan_identity') and state['plan_identity'] != _plan_identity(project):
                raise StudioError('План или настройки изменились. Начните новое видео: готовые результаты будут сохранены.', 409)
            old = service.jobs.get(state.get('job_id'), {})
            parents = _parents(service, state.get('job_id'), project_id)
            # A crash can leave the child's receipt durable before the parent
            # has recorded child_job_id. Inspect both sides of that relationship.
            children = [service.jobs.get(old.get('child_job_id'), {})]
            children.extend(j for j in service.jobs.values() if j.get('project_id') == project_id
                            and j.get('director_parent') in parents)
            for child in children:
                if child.get('kind') == 'render' and (child.get('submitted') or child.get('engine_prompt_completed')) and child.get('status') != 'completed':
                    raise StudioError('Проверьте состояние ранее отправленной генерации через восстановление задания; повторная отправка не выполнена.', 409)
        else:
            if project['scenes'][0].get('generation_mode','standard') not in ('standard','keyframes'):
                raise StudioError('Для исходного клипа используйте добавление начала или конца. Для нового фильма выберите описание или крайние кадры.', 409)
            if _needs_branch(project):
                project = _branch(service, project)
            project.pop('_continuous_prepared', None)
            source_scene = project['scenes'][0]
            hidden_refs = ([item['id'] for item in project.get('references', [])]
                           if source_scene.get('generation_mode') == 'keyframes'
                           and source_scene.get('keyframe_model', 'fl2va') == 'fl2va'
                           and not source_scene.get('refmods') else [])
            _configure(project, timing)
            project['continuous_video'] = {'context_method': payload.get('context_method', service.settings.get()['continuous_context_method']), 'hidden_reference_ids': hidden_refs, 'boundary_reference_policy': 'writer-observation-v2', 'total_duration': timing['seconds'], 'scene_count': len(timing['durations']),
                'completed_scenes': 0, 'take_ids': [], 'status': 'queued', 'job_id': None, 'export_id': None}
            project = service.store.save(project, 'continuous_plan')
        previous_job_id = state.get('job_id') if resume else None
        result = service.launch(project, 'continuous_video', lambda job: run(service, job), extra={
            'director_authorized': True, 'scene_count': len(project['scenes']), 'scene_index': None, 'previous_job_id': previous_job_id})
        project = service.store.get(project['id'])
        project['continuous_video'].update(job_id=result['job_id'], status='queued')
        service.store.save(project, 'continuous_started')
        return result


def _save_state(service, job, **values):
    with service.store.lock:
        project = service.store.get(job['project_id'])
        project['continuous_video'].update(values)
        service.store.save(project, 'continuous_progress')


def run(service, job):
    token = current.set(job['id'])
    director = Director(service, job)
    try:
        _save_state(service, job, status='running', job_id=job['id'])
        project = director.project()
        if not project.get('plan', '').strip():
            director.writer_ready()
            director.message('Сценарист готовит единое непрерывное действие', stage='planning')
            director.child(lambda: service.plan(director.pid, director.payload()))
            # The ordinary screenplay planner may suggest cuts: this mode keeps
            # the explicit continuous contract and the end anchor unconditionally.
            with service.store.lock:
                project = service.store.get(director.pid)
                for index, scene in enumerate(project['scenes']):
                    scene.update(continuity='none' if index == 0 else 'extender', context_frames=22)
                    if index and index == len(project['scenes']) - 1 and scene.get('media', {}).get('last_frame'):
                        scene['continuous_endpoint'] = True
                project['continuous_video']['plan_identity'] = _plan_identity(project)
                service.store.save(project, 'continuous_screenplay')
        service.approve(director.pid, director.payload())
        for index in range(len(director.project()['scenes'])):
            director.check()
            scene = director.project()['scenes'][index]
            if scene.get('accepted_take_id'): continue
            director.message(f'Часть {index + 1} из {job["scene_count"]}: подготовка', stage='prompt', scene_index=index,
                             progress=index / job['scene_count'])
            director.writer_ready()
            if not scene.get('prompt'):
                prompt_job = director.child(lambda: service.prepare_prompt(director.pid, index, director.payload()))
                if prompt_job.get('writer_result') is not None:
                    raise StudioError('План изменился во время подготовки промпта. Сохранённые части не перезаписаны.', 409)
                updated = director.project()
                before = updated['continuous_video'].get('plan_identity')
                after = _plan_identity(updated)
                if before:
                    expected = copy.deepcopy(before)
                    for field in ('description', 'control_card'):
                        expected['scenes'][index][field] = after['scenes'][index][field]
                    if expected != after:
                        raise StudioError('План или настройки изменились во время подготовки. Готовые части сохранены.', 409)
                _save_state(service, job, plan_identity=after)
            # Resume completed but not yet selected child; do not generate twice.
            # A resume may reuse only this run's own completed child and its
            # current take, with the exact accepted predecessor. Never match an
            # absent parent (ordinary unrelated render jobs have none).
            parent_ids = _parents(service, job['id'], director.pid)
            project = director.project()
            scene = project['scenes'][index]
            previous_id = project['scenes'][index - 1].get('accepted_take_id') if index else None
            old = None
            for candidate in reversed(list(service.jobs.values())):
                if (candidate.get('director_parent') not in parent_ids or candidate.get('project_id') != director.pid
                        or candidate.get('kind') != 'render' or candidate.get('scene_index') != index
                        or candidate.get('status') != 'completed'):
                    continue
                take = next((t for t in scene['takes'] if t.get('id') == candidate.get('take_id')), None)
                if (take and take.get('status') == 'completed' and not take.get('stale')
                        and (not index or take.get('config', {}).get('previous_take_id') == previous_id)):
                    old = candidate
                    break
            if old:
                child = old
            else:
                director.engine_ready()
                director.message(f'Часть {index + 1} из {job["scene_count"]}: генерация', stage='render')
                child = director.child(lambda: service.render(director.pid, index, director.payload()))
            director.check()
            service.accept(director.pid, index, director.payload(take_id=child['take_id'], **{'continue': False}),
                           selection_origin='continuous_video', authorization_id=job['id'], continuous=True)
            p = director.project()
            ids = [s['accepted_take_id'] for s in p['scenes'] if s.get('accepted_take_id')]
            _save_state(service, job, completed_scenes=len(ids), take_ids=ids)
        ids = [scene.get('accepted_take_id') for scene in director.project()['scenes']]
        _save_state(service, job, completed_scenes=len(ids), take_ids=ids)
        director.message('Сборка непрерывного видео', stage='export', scene_index=None)
        # A registered file may survive a crash before the export receipt was
        # finalized. Reuse only the exact selected chain and an existing file.
        from .single_film import source_path
        project = director.project()
        ids = [scene.get('accepted_take_id') for scene in project['scenes']]
        existing = None
        for item in reversed(project.get('exports', [])):
            if item.get('take_ids') == ids and not item.get('stale') and not item.get('source_take_id'):
                try:
                    if source_path(service.store.project_dir(director.pid), item).is_file():
                        existing = item
                        break
                except (StudioError, ValueError, OSError, TypeError, KeyError):
                    pass
        if existing:
            from .output_jobs import publish
            info = publish(service, job, export_id=existing['id'])
            with service.store.lock:
                project = service.store.get(director.pid)
                next(item for item in project['exports'] if item['id'] == existing['id']).update(info)
                service.store.save(project, 'output_saved')
            child = {'export_id': existing['id']}
        else:
            child = director.child(lambda: service.export(director.pid, director.payload()))
        job['export_id'] = child.get('export_id')
        job['result_url'] = service.project(director.pid).get('export_url')
        _save_state(service, job, status='completed', export_id=job['export_id'])
        service.finish(job, 'completed', 'Непрерывное видео собрано.')
    except Exception:
        _save_state(service, job, status='interrupted' if service.cancel_events[job['id']].is_set() else 'failed', previous_job_id=job['id'])
        raise
    finally:
        current.reset(token)
