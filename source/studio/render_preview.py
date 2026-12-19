"""Private, token-scoped rendezvous with an in-flight H3 sampler."""
import copy
import re
import shutil
import threading
import time
import uuid
from .storage import StudioError, atomic_json, read_json

_TOKEN = re.compile(r'[0-9a-f]{32}\Z')


def generation_settings(service, scene):
    """Keep only render inputs. Never persist provider settings or credentials."""
    from .lora_activation import scene_settings, context
    settings = scene_settings(service.settings.get(), scene)
    keys = ('text_encoder', 'comfy_path', 'h3_ref2va_model', 'h3_fl2va_model',
            'h3_video_vae', 'h3_turbo_models', 'h3_encoder_device', 'gpu_execution')
    return {**{k: copy.deepcopy(settings.get(k)) for k in keys},
            'active_lora': context(service.store.root, settings)}


def matches_settings(service, job):
    saved = job.get('preview_settings')
    if saved is None:
        return True
    scene = job['render_snapshot']['scenes'][job['scene_index']]
    try:
        return saved == generation_settings(service, scene)
    except (StudioError, OSError, ValueError):
        return False


def check_revision(service, parent, project, *, writer_id=None):
    state = parent['preview_retake']
    if (project['revision'] != state.get('expected_revision')
            or project.get('active_job_id') != writer_id
            or (writer_id and state.get('writer_job_id') != writer_id)
            or not matches_settings(service, parent)):
        raise StudioError('Проект или настройки изменились. Правка сохранена. Запустите превью с текущими настройками.', 409, code='preview_stale')


def expected_cancellation(job, entry):
    """Both websocket and history can report the sampler's intentional stop."""
    if not job.get('preview_cancel_requested') or job.get('preview', {}).get('state') != 'cancelled':
        return False
    errors = [item[1] for item in entry.get('status', {}).get('messages', [])
              if isinstance(item, (list, tuple)) and len(item) == 2 and item[0] == 'execution_error']
    if job.get('engine_error'):
        errors.append(job['engine_error'])
    return bool(errors) and all(
        isinstance(error, dict) and error.get('prompt_id', job.get('prompt_id')) == job.get('prompt_id')
        and str(error.get('node_id', '14')) == '14'
        and str(error.get('exception_message', '')).strip() == 'Preview cancelled'
        for error in errors)


def validate(payload):
    if 'preview' in payload and type(payload['preview']) is not bool:
        raise StudioError('Параметр preview должен быть true или false.')


def _folder(service, token):
    if not isinstance(token, str) or not _TOKEN.fullmatch(token):
        raise StudioError('Некорректный идентификатор превью.', 404)
    return service.store.root / 'runtime' / 'render-preview' / token


def _prune(service):
    root = service.store.root / 'runtime' / 'render-preview'
    if not root.is_dir():
        return
    live = {j.get('preview_token') for j in service.jobs.values() if j.get('status') in ('queued', 'running', 'cancelling')}
    for folder in root.iterdir():
        if not folder.is_dir() or not _TOKEN.fullmatch(folder.name) or folder.name in live:
            continue
        try:
            heartbeat = folder / 'heartbeat'
            if time.time() - heartbeat.stat().st_mtime < 86400:
                continue
            if read_json(folder / 'request.json', {}).get('token') == folder.name:
                shutil.rmtree(folder)
        except (OSError, ValueError):
            pass


def prepare(service, graph, config):
    if '14' not in graph or graph['14'].get('class_type') != 'SamplerCustomAdvanced':
        raise StudioError('Превью недоступно для этого метода. Можно запустить обычную генерацию.', 409)
    _prune(service)
    token = uuid.uuid4().hex
    folder = _folder(service, token)
    folder.mkdir(parents=True, exist_ok=False)
    # The node receives the exact runtime trim from node 9; this initial value
    # is only a placeholder in the rendezvous request.
    atomic_json(folder / 'request.json', {'token': token, 'trim_frames': 0, 'fps': 24, 'frames': int(config['frames'])})
    (folder / 'heartbeat').touch()
    node_id = str(max(int(k) for k in graph if str(k).isdigit()) + 1)
    inputs = graph['14']['inputs']
    graph[node_id] = {'class_type': 'StudioPreviewSampler', 'inputs': {'sampler': inputs['sampler'], 'token': token, 'latent_image': inputs['latent_image'], 'trim_frames': ['9', 2]}}
    inputs['sampler'] = [node_id, 0]
    return token


def refresh(service, job):
    folder = _folder(service, job['preview_token'])
    (folder / 'heartbeat').touch()
    ready = read_json(folder / 'ready.json', {})
    with service.store.lock:
        if ready.get('token') == job['preview_token'] and (folder / 'preview.mp4').is_file() and job.get('preview', {}).get('state') == 'preparing':
            job['preview'] = {'state': 'ready', 'url': '/api/jobs/' + job['id'] + '/preview', 'step': ready.get('step'), 'steps': ready.get('steps'), 'method': ready.get('method')}
            job['preview_was_ready'] = True
            service.persist_job(job)
        if job.get('preview', {}).get('state') == 'ready':
            from .preview_presence import check_presence
            check_presence(service, job)


def monitor(service, job, run):
    stop = threading.Event()
    def beat():
        while not stop.is_set() and not service.closing.is_set():
            try:
                refresh(service, job)
            except (OSError, ValueError, StudioError):
                # Missing or damaged protocol files must not approve a render.
                return
            if stop.wait(2):
                return
    thread = threading.Thread(target=beat, daemon=True, name='studio-preview-heartbeat')
    thread.start()
    try:
        return run()
    finally:
        stop.set()
        thread.join(timeout=3)


def cleanup(service, job):
    from .preview_presence import discard
    discard(service, job)
    try:
        shutil.rmtree(_folder(service, job['preview_token']), ignore_errors=True)
    except StudioError:
        pass
    if job.get('preview'):
        job['preview']['url'] = None
        if job['preview'].get('state') in ('preparing', 'ready'):
            job['preview']['state'] = 'cancelled'


def decide(service, job_id, action, confirm_stale=False):
    if action not in ('approve', 'cancel'):
        raise StudioError('Выберите approve или cancel.')
    with service.store.lock:
        initial = service.jobs.get(job_id)
        cancel_preparing = bool(action == 'cancel' and initial and initial.get('owned') and initial.get('preview_token') and initial.get('preview', {}).get('state') == 'preparing' and initial.get('status') in ('queued', 'running'))
    if cancel_preparing:
        service.cancel(job_id)
        with service.store.lock:
            initial['preview']['state'] = 'cancelled'
            service.persist_job(initial)
            return dict(initial['preview'])
    with service.store.lock:
        job = service.jobs.get(job_id)
        if not job or not job.get('owned') or not job.get('preview_token'):
            raise StudioError('Превью задания не найдено.', 404)
        state = job.get('preview', {}).get('state')
        target = 'approved' if action == 'approve' else 'cancelled'
        if state == target:
            return dict(job['preview'])
        if state != 'ready' or job.get('status') not in ('queued', 'running'):
            raise StudioError('Превью не ожидает решения.', 409)
        if action == 'approve':
            current = service.store.get(job['project_id'])
            if not confirm_stale and (current['revision'] != job.get('preview_revision') or not matches_settings(service, job)):
                raise StudioError('Проект изменился после запуска или версия снимка неизвестна. Продолжение завершит прежний расчёт без новых изменений. Подтвердите продолжение прежнего расчёта или запустите новое превью.', 409, code='preview_stale', preview_revision=job.get('preview_revision'), current_revision=current['revision'])
        folder = _folder(service, job['preview_token'])
        atomic_json(folder / 'decision.json', {'token': job['preview_token'], 'action': action})
        from .preview_presence import discard
        discard(service, job)
        job['preview']['state'] = target
        if action == 'cancel':
            job['preview_cancel_requested'] = True
            service.cancel_events[job_id].set()
        service.persist_job(job)
        return dict(job['preview'])


def video(service, job_id):
    with service.store.lock:
        job = service.jobs.get(job_id)
        if not job or not job.get('owned') or not job.get('preview_token') or job.get('preview', {}).get('state') not in ('ready', 'approved'):
            raise StudioError('Превью задания не найдено.', 404)
        return _folder(service, job['preview_token']) / 'preview.mp4'


def edit_context(service, job_id):
    with service.store.lock:
        job = service.jobs.get(job_id)
        if job and job.get('owned') and job.get('preview_retake', {}).get('state') == 'failed':
            state = job['preview_retake']
            return {**state['source'], 'draft': dict(state['input']), 'error': state.get('error'),
                    'attempt': state.get('attempt', 1), 'retryable': state.get('retryable', False)}
        if not job or not job.get('owned') or job.get('status') != 'running' or job.get('preview', {}).get('state') != 'ready':
            raise StudioError('Готовое превью задания не найдено.', 404)
        project = service.store.get(job['project_id'])
        if project['revision'] != job.get('preview_revision') or not matches_settings(service, job):
            raise StudioError('Проект изменился после запуска превью. Запустите новое превью.', 409, code='preview_stale')
        index, take_id = job['scene_index'], job['take_id']
        take = next((t for t in project['scenes'][index]['takes'] if t['id'] == take_id), None)
        request = read_json(service.store.project_dir(project['id']) / 'takes' / take_id / 'request.json', {})
        scene = request.get('scene') or {}
        if not take or not isinstance(scene.get('prompt'), str) or type(scene.get('seed')) is not int or not isinstance(job.get('render_snapshot'), dict):
            raise StudioError('Не найден полный снимок этого превью. Сохраните изменения и запустите новое.', 409)
        return {'project_id': project['id'], 'scene_index': index, 'take_id': take_id, 'prompt': scene['prompt'], 'seed': scene['seed']}


def retake_failed(service, parent_id, message, *, retryable=False, child_id=None):
    with service.store.lock:
        parent = service.jobs.get(parent_id)
        if parent and isinstance(parent.get('preview_retake'), dict):
            state = parent['preview_retake']
            current_child = state.get('job_id') or state.get('render_job_id') or state.get('writer_job_id')
            if child_id and current_child != child_id:
                return
            state.update(state='failed', error=str(message), retryable=retryable)
            service.persist_job(parent)


def retake_started(service, parent, job_id, kind):
    with service.store.lock:
        info = parent['preview_retake']
        info.update(state='started', job_id=job_id, error=None)
        info[kind + '_job_id'] = job_id
        child = service.jobs.get(job_id)
        if child:
            child['preview_retake_parent'] = parent['id']
            service.persist_job(child)
            if child.get('status') in ('failed', 'cancelled', 'interrupted'):
                info.update(state='failed', error=child.get('message') or 'Новое задание не запущено.')
        service.persist_job(parent)


def public_retake(value):
    return {k: v for k, v in value.items() if k not in ('input', 'source', 'expected_revision')}


def public_job(job):
    result = copy.deepcopy(job)
    result.pop('preview_settings', None)
    if isinstance(result.get('preview_retake'), dict):
        result['preview_retake'] = public_retake(result['preview_retake'])
    return result


def _receipt(job_id, state):
    failed = state['state'] == 'failed'
    receipt = {'job_id': job_id, 'revision_job_id': state.get('job_id'),
               'status': 'failed' if failed else 'revising', 'attempt': state.get('attempt', 1)}
    if failed:
        receipt.update(error=state.get('error'), retryable=state.get('retryable', False))
    return receipt


def revise(service, job_id, payload):
    from .seed_options import resolve_video_attempt, validate as validate_seed
    from .author_context import external_author
    if not isinstance(payload, dict):
        raise StudioError('Укажите параметры правки.')
    retry = payload.get('retry', False)
    if type(retry) is not bool or (retry and (type(payload.get('attempt')) is not int or payload['attempt'] < 1)):
        raise StudioError('Для повтора укажите retry=true и номер неудачной попытки attempt.')
    mode = payload.get('mode')
    if mode not in ('writer', 'prompt', 'seed'):
        raise StudioError('Выберите режим writer, prompt или seed.')
    if mode == 'writer' and (service.agent_mode or external_author.get()):
        raise StudioError('Внешний агент пишет промпт сам. Передайте готовый prompt в режиме prompt.', 409, code='external_author_required')
    feedback, prompt = payload.get('feedback'), payload.get('prompt')
    if mode == 'writer' and (not isinstance(feedback, str) or not feedback.strip() or len(feedback) > 20000):
        raise StudioError('Напишите замечание до 20000 символов.')
    if mode == 'prompt' and (not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 60000):
        raise StudioError('Напишите промпт до 60000 символов.')
    request_input = {k: payload[k] for k in ('mode', 'feedback', 'prompt', 'seed') if k in payload}
    with service.store.lock:
        job = service.jobs.get(job_id)
        if not job or not job.get('owned'):
            raise StudioError('Превью задания не найдено.', 404)
        previous = job.get('preview_retake')
        attempt = previous.get('attempt', 1) if previous else 0
        if previous and previous.get('input') == request_input and (not retry or payload['attempt'] == attempt - 1):
            return _receipt(job_id, previous)
        if retry:
            if (not previous or previous['state'] != 'failed' or not previous.get('retryable')
                    or payload['attempt'] != attempt or job.get('status') != 'cancelled' or job.get('submitted')):
                raise StudioError('Эта попытка уже завершена или не допускает повтор. Обновите состояние превью.', 409)
            context = previous['source']
            project = service.store.get(job['project_id'])
            check_revision(service, job, project)
        else:
            if previous:
                raise StudioError('Правка этого превью уже запущена.', 409)
            context = edit_context(service, job_id)
            project = service.store.get(context['project_id'])
        if mode == 'prompt':
            from .media_inputs import input_contract
            from .h3_prompt import validate_h3_prompt
            from .strict_motion import apply as apply_strict_motion
            source_project = job['render_snapshot']
            inputs = input_contract(source_project, context['scene_index'])
            validate_h3_prompt(apply_strict_motion(prompt, {}), inputs['picture_count'], video_count=inputs['video_count'], audio_count=inputs['audio_count'], h3_mode=inputs['h3_mode'])
        scene = copy.deepcopy(project['scenes'][context['scene_index']])
        used = {t.get('seed') for t in scene.get('takes', []) if type(t.get('seed')) is int}
        used.update(x for x in scene.get('_retake_seed_history', []) if type(x) is int)
        if 'seed' in payload:
            seed = payload['seed']
            validate_seed(seed, 'fixed')
            if seed in used or seed == context['seed']:
                raise StudioError('Этот seed уже использован в сцене; выберите свободный.', 409)
        else:
            scene['seed'] = context['seed']
            seed = resolve_video_attempt(scene, retake=True)
        state = {'state': 'starting' if retry else 'stopping', 'mode': mode, 'attempt': attempt + 1,
                 'retryable': False, 'expected_revision': project['revision'],
                 'job_id': None, 'writer_job_id': None, 'render_job_id': None,
                 'error': None, 'seed': seed, 'input': request_input, 'source': context}
        job['preview_retake'] = state
        try:
            service.persist_job(job)
            if not retry:
                decide(service, job_id, 'cancel')
        except Exception:
            if previous:
                job['preview_retake'] = previous
            else:
                job.pop('preview_retake', None)
            service.persist_job(job)
            raise
        threading.Thread(target=_continue_retake, args=(service, job_id), daemon=True, name='studio-preview-retake').start()
        return _receipt(job_id, state)


def _continue_retake(service, job_id):
    restarting = False
    try:
        deadline = time.monotonic() + 120
        while True:
            if service.closing.wait(.2):
                raise StudioError('Studio закрывается. Правка сохранена, автоматический запуск отменён.', 409)
            with service.store.lock:
                job = service.jobs[job_id]
                if job.get('status') == 'cancelled' and not job.get('submitted'):
                    break
                if job.get('status') not in ('queued', 'running', 'cancelling'):
                    raise StudioError('Остановку исходного расчёта подтвердить не удалось.', 409)
            if time.monotonic() >= deadline:
                raise StudioError('Остановку исходного расчёта подтвердить не удалось вовремя.', 409)
        with service.store.lock:
            state = job['preview_retake']
            state['state'] = 'starting'
            service.persist_job(job)
            context, data = state['source'], state['input']
            project = service.store.get(job['project_id'])
            check_revision(service, job, project)
            restarting = True
            index = context['scene_index']
            new_prompt = data.get('prompt') if state['mode'] == 'prompt' else context['prompt']
            if state['mode'] == 'writer':
                project = service.store.update(project['id'], {'revision': project['revision'], 'scenes': [{'index': index, 'prompt': new_prompt, 'seed': state['seed']}]})
                state['expected_revision'] = project['revision']
                receipt = service.rewrite(project['id'], index, {'revision': project['revision'], 'take_id': context['take_id'], 'feedback': data['feedback'], 'auto_render': True, 'preview': True}, preview_retake=job_id)
                state['expected_revision'] = receipt.get('revision', project['revision'])
                retake_started(service, job, receipt['job_id'], 'writer')
            else:
                receipt = service.render(project['id'], index, {'revision': project['revision'], 'prompt': new_prompt, 'seed': state['seed'], 'retake': True, 'preview': True}, preview_source=job)
                retake_started(service, job, receipt['job_id'], 'render')
    except Exception as exc:
        retake_failed(service, job_id, str(exc), retryable=restarting)
