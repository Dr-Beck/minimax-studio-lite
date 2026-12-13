"""Bounded user-delegated film selection over the native agent render pipeline.

The agent writes/rebinds prompts and polls jobs. No background loop or automatic
retry is hidden here. Confirmed failures can be retried by explicit request.
"""
import hashlib
import json
import math
import os
import copy

from .storage import StudioError, now, uid


def contract(project):
    # Only story and structure define the order. Inputs and generation controls
    # belong to future takes; selected takes keep their own immutable receipts.
    value = {k: project.get(k) for k in ('idea', 'plan', 'story_bible')}
    value['scenes'] = [{k: scene.get(k) for k in ('id', 'title', 'description', 'duration', 'control_card')}
                       for scene in project['scenes']]
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def record(project, authorization_id=None, *, allow_exporting=False):
    value = project.get('agent_film')
    if not value or (authorization_id is not None and value['id'] != authorization_id):
        raise StudioError('Нет действующего разрешения на автономный фильм.', 409)
    if value['state'] != 'active' and not (allow_exporting and value['state'] == 'exporting'):
        raise StudioError('Автономный фильм остановлен или уже собран.', 409)
    if value.get('host_pid') != os.getpid():
        raise StudioError('Studio была закрыта. Продолжение автоматически не возобновляется.', 409)
    if value['contract'] != contract(project):
        raise StudioError('Сценарий или структура фильма изменились. Нужно новое разрешение на фильм.', 409)
    for item in value['prefix'] + value['selected']:
        if project['scenes'][item['index']].get('accepted_take_id') != item['take_id']:
            raise StudioError('Выбранная цепочка фильма изменилась. Автономный режим остановлен.', 409)
    return value


def retryable(attempt, job):
    if not attempt:
        return False
    if attempt.get('job_id'):
        if job.get('status') in ('failed', 'cancelled'):
            return not job.get('submitted') and not job.get('engine_prompt_completed')
        if job.get('status') == 'interrupted' and not job.get('submitted') and not job.get('engine_prompt_completed'):
            return (not job.get('submit_started_at') or (job.get('force_stopped') or {}).get('stopped') is True
                    or job.get('kind') == 'export' and job.get('export_stage_finished') is True)
        return False
    return attempt.get('state') == 'failed' and not attempt.get('take_id')


def advance_preserved(project, authorization):
    from .take_dependencies import uses_previous
    while authorization['start_index'] + len(authorization['selected']) < len(project['scenes']):
        index = authorization['start_index'] + len(authorization['selected'])
        scene = project['scenes'][index]
        take = next((row for row in scene['takes'] if row['id'] == scene.get('accepted_take_id')), None)
        if not take or take.get('status') != 'completed' or take.get('stale'):
            break
        if uses_previous(take.get('config', {})) and take['config'].get('previous_take_id') != project['scenes'][index-1].get('accepted_take_id'):
            break
        authorization['selected'].append({'index': index, 'take_id': take['id']})


def view(service, project_id):
    # Film status must not depend on unrelated job snapshots or recovery data.
    p = copy.deepcopy(service.store.get(project_id))
    from .single_film import add_single_films
    add_single_films(p, service.store.project_dir(project_id))
    exports = p.get('exports', [])
    current = next((e.get('url') for e in reversed(exports) if e.get('url') and not e.get('stale')), None)
    current = current or next((e.get('url') for e in reversed(exports) if e.get('url')), None)
    films = {'exports': exports, 'export_url': current}
    a = p.get('agent_film')
    if not a:
        command = None
        if not p.get('plan_approved') and p.get('plan', '').strip() and all(x.get('description', '').strip() for x in p['scenes']):
            command = {'action': 'approve_plan', 'project_id': project_id, 'request_id': uid(), 'payload': {'revision': p['revision']}}
        next_step = 'approve_plan' if command else ('film_authorize after user requests a complete film' if p.get('plan_approved') else 'prepare plan and scene descriptions')
        return {'authorized': False, 'revision': p['revision'], 'next': next_step, 'next_action': command, **films}
    problem = None
    if a['state'] in ('active', 'exporting'):
        try:
            record(p, allow_exporting=True)
        except StudioError as exc:
            problem = str(exc)
    index = a['start_index'] + len(a['selected'])
    attempt = a['attempts'].get(str(index))
    job = service.jobs.get((attempt or {}).get('job_id'), {})
    next_action = 'export' if index == len(p['scenes']) else 'run'
    recoverable = bool(getattr(service, 'sample_recovery_available', lambda _job: False)(job))
    if attempt:
        next_action = ('wait' if job.get('status') in ('queued', 'running', 'cancelling') else
                       'select' if job.get('status') == 'completed' else
                       'reconnect' if recoverable and job.get('status') in ('interrupted', 'failed', 'cancelled') else
                       'retry' if retryable(attempt, job) else
                       'reconnect' if job.get('status') in ('interrupted', 'failed', 'cancelled') and (job.get('submitted') or job.get('engine_prompt_completed')) else 'inspect')
    if problem or a['state'] != 'active':
        next_action = 'blocked' if problem else a['state']
    state = a['state']
    export_attempt = a.get('export_attempt')
    if not export_attempt and a.get('export_job_id'):
        export_attempt = {'state': 'submitted', 'job_id': a['export_job_id']}
    if not export_attempt and a.get('export_attempted'):
        export_attempt = {'state': 'dispatching'}
    export = service.jobs.get((export_attempt or {}).get('job_id'), {})
    if not problem and state in ('active', 'exporting') and index == len(p['scenes']) and export_attempt:
        if export.get('status') == 'completed':
            state, next_action = 'completed', 'result'
        elif retryable(export_attempt, export):
            next_action = 'retry_export'
        elif export.get('status') in ('failed', 'cancelled', 'interrupted') and (export.get('submitted') or export.get('engine_prompt_completed')):
            next_action = 'reconnect_export'
        elif export.get('status') in ('queued', 'running', 'cancelling'):
            next_action = 'wait_export'
        else:
            next_action = 'inspect_export'
    prompt_readiness = None
    if next_action in ('run', 'retry') and index < len(p['scenes']):
        from .prompt_state import state as prompt_state
        prompt_readiness = prompt_state(p, index)
        if prompt_readiness != 'ready':
            next_action = 'inspect_inputs'
    next_command = None
    if next_action in ('run', 'retry', 'select'):
        next_command = {'action': 'film_select' if next_action == 'select' else 'film_run',
                        'project_id': project_id, 'request_id': uid(),
                        'payload': {'revision': p['revision'], 'authorization_id': a['id'], 'scene_index': index}}
        if next_action == 'retry':
            next_command['payload']['retry'] = True
    elif next_action == 'reconnect':
        next_command = {'action': 'reconnect', 'request_id': uid(), 'payload': {'job_id': attempt['job_id']}}
    elif next_action == 'retry_export':
        next_command = {'action': 'film_export', 'project_id': project_id, 'request_id': uid(),
                        'payload': {'revision': p['revision'], 'authorization_id': a['id'], 'retry': True}}
    elif next_action == 'export':
        next_command = {'action': 'film_export', 'project_id': project_id, 'request_id': uid(),
                        'payload': {'revision': p['revision'], 'authorization_id': a['id']}}
    elif next_action == 'result':
        next_command = {'tool': 'studio_read', 'arguments': {'kind': 'result', 'project_id': project_id}}
    elif next_action == 'inspect_inputs':
        next_command = {'tool': 'studio_read', 'arguments': {'kind': 'inputs', 'project_id': project_id, 'scene_index': index}}
    elif next_action == 'reconnect_export':
        next_command = {'action': 'reconnect', 'request_id': uid(), 'payload': {'job_id': export_attempt['job_id']}}
    elif next_action in ('wait_export', 'inspect_export') and export_attempt:
        if export.get('id'):
            next_command = {'tool': 'studio_read', 'arguments': {'kind': 'job', 'job_id': export_attempt['job_id'], **({'wait': True, 'summary': True, 'timeout': 600} if next_action == 'wait_export' else {})}}
        elif export_attempt.get('request_id'):
            next_command = {'tool': 'studio_read', 'arguments': {'kind': 'request', 'request_id': export_attempt['request_id']}}
        else:
            next_command = {'tool': 'studio_read', 'arguments': {'kind': 'status'}}
    elif next_action in ('wait', 'inspect') and attempt:
        if job.get('id'):
            next_command = {'tool': 'studio_read', 'arguments': {'kind': 'job', 'job_id': attempt['job_id'], **({'wait': True, 'summary': True, 'timeout': 600} if next_action == 'wait' else {})}}
        elif attempt.get('request_id'):
            next_command = {'tool': 'studio_read', 'arguments': {'kind': 'request', 'request_id': attempt['request_id']}}
        else:
            next_command = {'tool': 'studio_read', 'arguments': {'kind': 'status'}}
    candidates = []
    if index < len(p['scenes']):
        entries = [*a.get('attempt_history', {}).get(str(index), []), *([attempt] if attempt else [])]
        for entry in entries:
            if entry is not attempt and job.get('status') in ('queued', 'running', 'cancelling'):
                continue
            candidate_job = service.jobs.get(entry.get('job_id'), {})
            take = next((t for t in p['scenes'][index]['takes'] if t['id'] == entry.get('take_id')), None)
            if take and take.get('status') == 'completed' and not take.get('stale') and candidate_job.get('status') == 'completed' and candidate_job.get('take_id') == take['id']:
                candidates.append({'take_id': take['id'], 'job_id': entry['job_id'], 'current': entry is attempt})
    generation_review = None
    if next_action in ('run', 'retry', 'inspect_inputs') and hasattr(service, 'settings'):
        from .agent_generation_review import review
        generation_review = review(service, p)
    return {'authorized': True, 'authorization_id': a['id'], 'state': state, 'revision': p['revision'],
            'target_seconds': a['target_seconds'], 'planned_seconds': a['planned_seconds'],
            'expected_seconds': a['expected_seconds'],
            'scene_count': len(p['scenes']), 'selected_count': a['start_index'] + len(a['selected']),
            'next_scene_index': index if index < len(p['scenes']) else None,
            'next': next_action, 'job_id': job.get('id'), 'job_status': job.get('status'),
            'export_job_id': a.get('export_job_id'), 'problem': problem,
            'export_attempt': export_attempt, 'export_history': a.get('export_history', []),
            'next_action': next_command, 'prompt_readiness': prompt_readiness, 'generation_review': generation_review, 'attempt': attempt, 'eligible_takes': candidates, 'job_message': job.get('message'),
            'attempt_history': a.get('attempt_history', {}).get(str(index), []),
            'retake_count': len(a.get('retake_history', {}).get(str(index), [])),
            'retake_history': a.get('retake_history', {}).get(str(index), []),
            'user_reviewed': False, 'policy': 'explicit retry only; no automatic retry; no visual judgement', **films}


def authorize(console, pid, payload):
    s = console.service
    with s.store.lock:
        p = s.checked(pid, payload)
        instruction = payload.get('user_instruction')
        seconds = payload.get('target_seconds')
        if not isinstance(instruction, str) or not instruction.strip() or len(instruction) > 20000:
            raise StudioError('Нужно исходное поручение пользователя сделать фильм целиком.')
        if type(seconds) not in (int, float) or not math.isfinite(seconds) or seconds <= 0:
            raise StudioError('Укажите конечную длительность заказанного фильма в секундах.')
        if p.get('workspace') in ('audio', 'clip_edit', 'refmod') or not p.get('plan_approved'):
            raise StudioError('Сначала подготовьте и утвердите сценарий обычного фильма.', 409)
        prior = p.get('agent_film')
        resuming = bool(prior and prior.get('state') in ('active', 'exporting'))
        planned = sum(x['duration'] for x in p['scenes'])
        if abs(planned - seconds) > 1 / 24:
            raise StudioError('Сумма длительностей сцен должна совпадать с заказанной длительностью.', 409)
        if resuming and prior.get('host_pid') == os.getpid() and prior['contract'] == contract(p):
            return view(s, pid)
        prefix = []
        for i, scene in enumerate(p['scenes']):
            tid = scene.get('accepted_take_id')
            if not tid:
                break
            take = next((t for t in scene['takes'] if t['id'] == tid), {})
            if take.get('status') != 'completed' or take.get('stale'):
                raise StudioError('Ранее выбранная сцена устарела.', 409)
            prefix.append({'index': i, 'take_id': tid})
        if len(prefix) == len(p['scenes']) and not resuming:
            raise StudioError('Все сцены уже выбраны. Выполните export или добавьте продолжение.', 409)
        expected = 0
        from .render_spec import render_timing
        for i, scene in enumerate(p['scenes']):
            context = scene['context_frames'] if i and (scene.get('generation_mode', 'standard') == 'standard' or scene.get('continuous_endpoint') is True) and scene['continuity'] != 'none' else 0
            render_timing(scene['duration'], context) # Validate native sampling budget separately.
            expected += round(scene['duration']*24)/24
        if resuming:
            # Keep exact dispatched attempts and chosen chain across explicit
            # reauthorization; a ready take is never re-rendered implicitly.
            for item in prior['prefix'] + prior['selected']:
                if item['index'] >= len(p['scenes']) or p['scenes'][item['index']].get('accepted_take_id') != item['take_id']:
                    raise StudioError('Выбранная цепочка фильма изменилась. Проверьте выбранные дубли.', 409)
            if prefix != prior['prefix'] + prior['selected']:
                raise StudioError('Выбранная цепочка фильма изменилась. Проверьте выбранные дубли.', 409)
        for i in range(len(prefix), len(p['scenes'])):
            scene = p['scenes'][i]
            attempt = prior.get('attempts', {}).get(str(i)) if resuming else None
            history = prior.get('attempt_history', {}).get(str(i), []) if resuming else []
            owned = {entry.get('take_id') for entry in [*history, *([attempt] if attempt else [])]}
            if resuming:
                owned.update(prior.get('preserved_takes', {}).get(str(i), []))
            if scene.get('accepted_take_id') or any(t['id'] not in owned for t in scene['takes']):
                raise StudioError('Автономный запуск требует новых сцен без дублей; готовые варианты выберите вручную.', 409)
            if scene.get('generation_mode', 'standard') not in ('standard', 'keyframes'):
                raise StudioError('Составные интро/аутро содержат исходное видео сверх длительности сцены. Для автономного фильма используйте обычную сцену или ключевые кадры.', 409)
            # Validate references/cast before starting the first costly render.
            console.validate_inputs(p, i, require_prompt=False)
            if scene.get('generation', {}).get('pipeline') == 'deno_7_1':
                from .deno_profile import availability
                if not availability(s.store.root, s.settings.get())['available']:
                    raise StudioError('Для одной из сцен не установлен комплект 7+1. Фильм не запущен.', 409)
        p['agent_film'] = {'id': uid(), 'state': prior['state'] if resuming else 'active', 'created_at': now(), 'host_pid': os.getpid(),
            'user_instruction': instruction.strip(), 'target_seconds': seconds, 'planned_seconds': planned,
            'expected_seconds': expected,
            'contract': contract(p),
            'prefix': prior['prefix'] if resuming else prefix,
            'start_index': prior['start_index'] if resuming else len(prefix),
            'selected': prior['selected'] if resuming else [], 'attempts': prior['attempts'] if resuming else {},
            'attempt_history': prior.get('attempt_history', {}) if resuming else {},
            'retake_history': prior.get('retake_history', {}) if resuming else {}}
        if resuming:
            for key in ('export_attempted', 'export_attempt', 'export_job_id', 'export_history', 'revision_history', 'preserved_takes'):
                if key in prior:
                    p['agent_film'][key] = prior[key]
        s.store.save(p, 'agent_film_authorized')
        return view(s, pid)


def revise(console, project, payload):
    """Explicitly replace a delegated cut and authorize the named suffix."""
    s = console.service; pid = project['id']; prior = project.get('agent_film')
    if not prior or prior.get('id') != payload.get('authorization_id'):
        raise StudioError('Не найдено разрешение на исходный фильм.', 409)
    index = payload.get('scene_index'); through = payload.get('reshoot_through')
    if type(index) is not int or type(through) is not int or not 0 <= index <= through < len(project['scenes']):
        raise StudioError('Укажите сцену и последний индекс явно переснимаемого диапазона.')
    instruction = payload.get('user_instruction')
    if not isinstance(instruction, str) or not instruction.strip():
        raise StudioError('Укажите поручение пользователя на пересмотр фильма.')
    active = s.jobs.get(project.get('active_job_id'), {})
    if active.get('status') in ('queued', 'running', 'cancelling'):
        raise StudioError('Дождитесь завершения текущего задания проекта.', 409,
                          next_action={'tool':'studio_read','arguments':{'kind':'job','job_id':active['id']}})
    scene = project['scenes'][index]
    take = next((row for row in scene['takes'] if row['id'] == payload.get('take_id')), None)
    if not take or take.get('status') != 'completed' or take.get('stale'):
        raise StudioError('Выберите готовый актуальный дубль.', 409)
    for previous in project['scenes'][:index]:
        selected = next((row for row in previous['takes'] if row['id'] == previous.get('accepted_take_id')), None)
        if not selected or selected.get('status') != 'completed' or selected.get('stale'):
            raise StudioError('Сначала выберите готовые предыдущие сцены.', 409)
    from .take_dependencies import dependencies, uses_previous
    if index and uses_previous(take.get('config', {})) and take['config'].get('previous_take_id') != project['scenes'][index-1].get('accepted_take_id'):
        raise StudioError('Исходная предыдущая сцена изменилась; выберите совместимый дубль.', 409)
    changed = {scene.get('accepted_take_id')} if scene.get('accepted_take_id') != take['id'] else set()
    affected = []
    for i in range(index + 1, len(project['scenes'])):
        for row in project['scenes'][i]['takes']:
            if dependencies(row) & changed:
                changed.add(row['id'])
        if i > through and project['scenes'][i].get('accepted_take_id') in changed:
            affected.append(i)
    if affected:
        extended = {**payload, 'reshoot_through': max(affected)}
        raise StudioError('За пределами выбранного диапазона есть зависимые сцены. Включите их в пересмотр.', 409,
                          alternative={'action':'film_revise','project_id':pid,'request_id':uid(),
                                       'payload':extended,'affected_scenes':affected})
    boundary_verified = False
    if index and take.get('config', {}).get('continuity') == 'extender':
        from .boundary_review import boundary_review_plan, validate_boundary_review
        try:
            validate_boundary_review(project, s.store.project_dir(pid), index, take)
        except StudioError as review_error:
            try:
                boundary_review_plan(project, s.store.project_dir(pid), index, take['id'])
            except StudioError:
                raise review_error
            raise StudioError(str(review_error), review_error.status, alternative={
                'action':'review','project_id':pid,'request_id':uid(),
                'payload':{'revision':project['revision'],'scene_index':index,'take_id':take['id']}}) from review_error
        boundary_verified = True
    history = copy.deepcopy(prior.get('revision_history', []))
    previous = copy.deepcopy({key:value for key,value in prior.items() if key != 'revision_history'})
    previous['scene_selections'] = [{'index':i,'take_id':row.get('accepted_take_id'),
                                     'selection':copy.deepcopy(row.get('selection'))}
                                    for i,row in enumerate(project['scenes'])]
    history.append(previous)
    authorization_id = uid()
    prefix = [{'index':i,'take_id':take['id'] if i == index else project['scenes'][i].get('accepted_take_id')}
              for i in range(index + 1)]
    attempts_history = copy.deepcopy(prior.get('attempt_history', {}))
    for key, attempt in prior.get('attempts', {}).items():
        if int(key) > index:
            attempts_history.setdefault(key, []).append(copy.deepcopy(attempt))
    authorization = {'id':authorization_id,'state':'active','created_at':now(),'host_pid':os.getpid(),
        'user_instruction':instruction.strip(),'target_seconds':prior['target_seconds'],
        'planned_seconds':prior['planned_seconds'],'expected_seconds':prior['expected_seconds'],
        'contract':contract(project),'prefix':prefix,'start_index':index+1,'selected':[],
        'attempts':{},'attempt_history':attempts_history,'revision_history':history,
        'preserved_takes':{str(i):[row['id'] for row in project['scenes'][i]['takes']]
                           for i in range(index+1,through+1)}}
    s.accept(pid, index, {'revision':project['revision'], 'take_id':take['id']},
             selection_origin='delegated', authorization_id=authorization_id,
             film_revision={'authorization':authorization,'reshoot_through':through,
                            'boundary_verified':boundary_verified})
    return view(s,pid)


def dispatch(console, action, pid, payload):
    s = console.service
    if action == 'film_authorize':
        return authorize(console, pid, payload)
    with s.store.lock:
        p = s.store.get(pid)
        if action == 'film_stop':
            a = p.get('agent_film')
            if not a or a['id'] != payload.get('authorization_id'):
                raise StudioError('Не найдено разрешение на фильм.', 409)
            a['state'] = 'stopped'; a['stopped_at'] = now()
            s.store.save(p, 'agent_film_stopped')
            result = view(s, pid)
            active = next((entry.get('job_id') for entry in a.get('attempts', {}).values() if s.jobs.get(entry.get('job_id'), {}).get('status') in ('queued', 'running', 'cancelling')), None)
            if not active and s.jobs.get(a.get('export_job_id'), {}).get('status') in ('queued', 'running', 'cancelling'):
                active = a['export_job_id']
            return {**result, 'active_job_id': active, 'cancel_if_requested': {'action': 'cancel', 'request_id': uid(), 'payload': {'job_id': active}} if active else None, 'note': 'Active render is not cancelled; use cancel with its exact owned job_id if requested.'}
        p = s.checked(pid, payload)
        if action == 'film_revise':
            return revise(console, p, payload)
        if not payload.get('authorization_id'):
            raise StudioError('Укажите authorization_id разрешённого фильма.', 409)
        a = record(p, payload.get('authorization_id'), allow_exporting=action == 'film_export')
        index = a['start_index'] + len(a['selected'])
        if action == 'film_export':
            if index != len(p['scenes']):
                raise StudioError('Сначала завершите все сцены фильма.', 409)
            attempt = a.get('export_attempt')
            if not attempt and a.get('export_job_id'):
                attempt = {'state': 'submitted', 'job_id': a['export_job_id']}
            if not attempt and a.get('export_attempted'):
                attempt = {'state': 'dispatching'}
            if attempt:
                job = s.jobs.get(attempt.get('job_id'), {})
                if payload.get('retry') is not True or not retryable(attempt, job):
                    raise StudioError('Проверьте film/job: завершённую ошибкой или отменённую сборку можно повторить через retry=true; активную, готовую или неизвестную не запускайте заново.', 409)
                previous = dict(attempt)
                if job:
                    previous.update(job_status=job.get('status'), job_message=job.get('message'),
                                    job_error_details=job.get('error_details'))
                a.setdefault('export_history', []).append(previous)
            from .author_context import request_id
            a['export_attempt'] = {'state': 'dispatching', 'created_at': now(), 'request_id': request_id.get()}
            a['export_attempted'] = True
            s.store.save(p, 'agent_film_export_attempt')
            active_before = p.get('active_job_id')
            try:
                options = {key: payload[key] for key in ('fps', 'interpolation', 'rtx') if key in payload}
                result = s.export(pid, {'revision': p['revision'], **options})
            except Exception as exc:
                p = s.store.get(pid);a = p['agent_film'];failed = a['export_attempt']
                job = next((j for j in s.jobs.values() if j.get('agent_request_id') == request_id.get()
                             and j.get('project_id') == pid and j.get('kind') == 'export'), None) if request_id.get() else None
                if job:
                    failed.update(state='submitted', job_id=job['id']);a.update(state='exporting', export_job_id=job['id'])
                elif p.get('active_job_id') == active_before:
                    failed['state'] = 'failed'
                failed['error'] = str(exc)[:1500]
                s.store.save(p, 'agent_film_export_failed')
                raise
            p = s.store.get(pid);a = p['agent_film']
            a.update(state='exporting', export_job_id=result['job_id'])
            a['export_attempt'].update(state='submitted', job_id=result['job_id'])
            s.store.save(p, 'agent_film_export_started')
            return result
        if index >= len(p['scenes']) or payload.get('scene_index') != index:
            raise StudioError('Разрешена только следующая сцена в порядке фильма.', 409)
        attempt = a['attempts'].get(str(index))
        is_retake = action == 'film_retake'
        if is_retake:
            job = s.jobs.get((attempt or {}).get('job_id'), {})
            scene = p['scenes'][index]
            take_id = payload.get('take_id')
            take = next((t for t in scene['takes'] if t['id'] == take_id), None)
            if (not attempt or attempt.get('take_id') != take_id or job.get('take_id') != take_id
                    or job.get('status') != 'completed' or not take or take.get('status') != 'completed'
                    or take.get('stale') or scene.get('accepted_take_id')):
                raise StudioError('Переснять можно только текущий готовый непринятый дубль автономной сцены.', 409)
            prompt, reason, limit = payload.get('prompt', scene.get('prompt')), payload.get('reason'), payload.get('max_retakes')
            if not isinstance(prompt, str) or not prompt.strip():
                raise StudioError('Для пересъёмки нужен непустой промпт.')
            if not isinstance(reason, str) or not reason.strip() or len(reason) > 20000:
                raise StudioError('Укажите причину пересъёмки до 20000 символов.')
            if type(limit) is not int or limit < 0:
                raise StudioError('max_retakes должен быть неотрицательным целым числом.')
            history = a.setdefault('retake_history', {}).setdefault(str(index), [])
            from .author_context import request_id
            if request_id.get() and any(row.get('request_id') == request_id.get() for row in history):
                raise StudioError('Пересъёмка с этим request_id уже записана. Проверьте film/job/request.', 409)
            if len(history) >= limit:
                raise StudioError('Достигнут указанный лимит пересъёмок сцены.', 409)
            history.append({'take_id': take_id, 'reason': reason.strip(), 'prompt': prompt,
                            'request_id': request_id.get(), 'created_at': now()})
            s.store.save(p, 'agent_film_retake_reserved')
            s.store.update(pid, {'revision': p['revision'], 'scenes': [{'index': index, 'prompt': prompt}]})
            p = s.store.get(pid); a = p['agent_film']; attempt = a['attempts'][str(index)]
        if action == 'film_run' or is_retake:
            if attempt and not is_retake:
                job = s.jobs.get(attempt.get('job_id'), {})
                if payload.get('retry') is not True or not retryable(attempt, job):
                    raise StudioError('Проверьте film/job: завершённую ошибкой или отменённую попытку можно повторить через retry=true; активную, готовую или неизвестную не запускайте заново.', 409)
            history = a.get('attempt_history', {}).get(str(index), [])
            owned = {entry.get('take_id') for entry in [*history, *([attempt] if attempt else [])]}
            owned.update(a.get('preserved_takes', {}).get(str(index), []))
            if any(t['id'] not in owned for t in p['scenes'][index]['takes']) or p['scenes'][index].get('accepted_take_id'):
                raise StudioError('В сцене появились другие дубли. Автономный запуск остановлен.', 409)
            console.prepare(pid, {'revision': p['revision'], 'scene_index': index})
            if attempt:
                previous = dict(attempt)
                if job:
                    previous.update(job_status=job.get('status'), job_message=job.get('message'),
                                    job_error_details=job.get('error_details'))
                a.setdefault('attempt_history', {}).setdefault(str(index), []).append(previous)
            # Consume before the native launch; uncertain transport/crash is never replayed.
            from .author_context import request_id
            a['attempts'][str(index)] = {'state': 'dispatching', 'created_at': now(), 'request_id': request_id.get()}
            s.store.save(p, 'agent_film_render_attempt')
            known_takes = {take['id'] for take in p['scenes'][index]['takes']}
            try:
                result = s.render(pid, index, {'revision': p['revision'], **({'retake': True} if is_retake else {})})
            except Exception as exc:
                p = s.store.get(pid)
                failed = p['agent_film']['attempts'][str(index)]
                job = next((j for j in s.jobs.values() if j.get('agent_request_id') == request_id.get()
                            and j.get('project_id') == pid), None) if request_id.get() else None
                if job:
                    failed.update(state='submitted', job_id=job['id'], take_id=job.get('take_id'))
                elif not any(t['id'] not in known_takes for t in p['scenes'][index]['takes']):
                    failed['state'] = 'failed'
                failed['error'] = str(exc)[:1500]
                s.store.save(p, 'agent_film_render_failed')
                raise
            p = s.store.get(pid);job=s.jobs[result['job_id']]
            p['agent_film']['attempts'][str(index)].update(state='submitted', job_id=job['id'], take_id=job['take_id'])
            s.store.save(p, 'agent_film_render_started')
            return result
        if action == 'film_select':
            chosen_id = payload.get('take_id')
            entries = [*a.get('attempt_history', {}).get(str(index), []), *([attempt] if attempt else [])]
            chosen = next((entry for entry in entries if entry.get('take_id') == chosen_id), None) if chosen_id is not None else attempt
            if not chosen or chosen.get('state') != 'submitted':
                raise StudioError('Нет запущенного дубля этой автономной сцены.', 409)
            if chosen is not attempt and attempt and s.jobs.get(attempt.get('job_id'), {}).get('status') in ('queued', 'running', 'cancelling'):
                raise StudioError('Текущий дубль ещё выполняется. Дождитесь его завершения или отдельно отмените своё задание перед выбором другого дубля.', 409)
            job = s.jobs.get(chosen.get('job_id'), {})
            take = next((t for t in p['scenes'][index]['takes'] if t['id'] == chosen.get('take_id')), None)
            if job.get('status') != 'completed' or job.get('take_id') != chosen.get('take_id') or not take or take.get('status') != 'completed' or take.get('stale'):
                raise StudioError('Сцена ещё не завершена успешно. Не выбирайте повреждённый результат.', 409)
            if p['scenes'][index].get('accepted_take_id') not in (None, chosen['take_id']):
                raise StudioError('Пользователь выбрал другой дубль. Автономный выбор остановлен.', 409)
            s.accept(pid, index, {'revision': p['revision'], 'take_id': chosen['take_id']},
                              selection_origin='delegated', authorization_id=a['id'])
            p = s.store.get(pid);p['agent_film']['selected'].append({'index':index,'take_id':chosen['take_id']})
            advance_preserved(p, p['agent_film'])
            s.store.save(p, 'agent_film_scene_selected')
            return view(s, pid)
        raise StudioError('Неизвестная команда автономного фильма.')
